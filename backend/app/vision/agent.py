import asyncio
import base64
import logging
import time
from pathlib import Path
from typing import Any

from ..agents.base import BaseAgent, install_shutdown_signal_handlers
from ..config import Config
from ..contracts import FacialReflexEvent, Topics, VisionDescription
from ..llm import build_llm_client
from .appraisal import VisualAppraisalService
from .links import CameraLink, ScreenLink
from .reflex import FacialReflexTracker, score_blendshapes

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore[assignment]  # optional dependency; guarded at every call site

try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_tasks
    from mediapipe.tasks.python import vision as mp_vision
except ImportError:
    mp = None
    mp_tasks = None
    mp_vision = None  # type: ignore[assignment]  # optional dependency; guarded at every call site

# Default location for the Face Landmarker model, resolved from this
# module's own path rather than the process cwd -- see the
# FACIAL_REFLEX_MODEL_PATH comment in config.py for why that distinction is
# not academic in this codebase. Three parents up from app/vision/agent.py
# lands at backend/, matching where models/whisper and models/sensevoice
# already live.
_DEFAULT_FACE_LANDMARKER_PATH = (
    Path(__file__).resolve().parents[2]
    / "models"
    / "mediapipe"
    / "face_landmarker.task"
)

# Distance estimation parameters
ASSUMED_FACE_WIDTH_M = 0.15
MIN_DISTANCE_M = 0.2
MAX_DISTANCE_M = 5.0
HAAR_SCALE_FACTOR = 1.1
HAAR_MIN_NEIGHBORS = 4

logger = logging.getLogger("vision_agent")


class VisionAgent(BaseAgent):
    """
    VisionAgent — Visual Perception & Scene Appraisal.
    Captures visual context, runs VLM appraisal, and publishes
    both raw frames and semantic descriptions to the NATS mesh.
    """

    def __init__(self, fps=1.0, facial_reflex_model_path: str | Path | None = None):
        super().__init__(name="vision_agent")
        self.screen = ScreenLink()
        self.camera = CameraLink()
        self.source = "screen"  # screen | camera
        self.fps = fps
        self.running = False
        self.can_capture = False
        self.health_file = getattr(Config, "VISION_HEALTH_FILE", "")

        # VLM Appraisal Pipeline
        self.vlm_enabled = Config.VLM_ENABLED
        self.vlm_client = None
        self.appraisal = None

        if self.vlm_enabled:
            self.vlm_client = build_llm_client(
                base_url=Config.OLLAMA_URL, model=Config.VLM_MODEL
            )
            self.appraisal = VisualAppraisalService(
                ollama_client=self.vlm_client,
                model=Config.VLM_MODEL,
                interval=Config.VLM_APPRAISAL_INTERVAL,
                prompt=Config.VLM_PROMPT,
                breaker_failure_threshold=Config.VLM_BREAKER_FAILURE_THRESHOLD,
                breaker_cooldown_s=Config.VLM_BREAKER_COOLDOWN_S,
            )

        # P1-7: true while a cognitive turn is in flight (chat.input seen,
        # no chat.output done=True yet), so _capture_loop can suspend VLM
        # appraisal for its duration rather than contend with the
        # conversational LLM on the same Ollama endpoint. Bounded by
        # LLM_STREAM_MAX_SECONDS so a dropped/never-arriving `done` cannot
        # blind vision permanently.
        self._turn_in_flight = False
        self._turn_started_at = 0.0

        # M3-P6: previously rebuilt from XML on every single call inside the
        # hot capture loop. Built once here instead, and detection itself
        # runs off the event loop (see _calculate_user_distance's caller in
        # _run_appraisal) since detectMultiScale is a blocking C call.
        self._face_cascade = None
        if cv2 is not None:
            try:
                cascade_path = (
                    cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
                )
                self._face_cascade = cv2.CascadeClassifier(cascade_path)
            except Exception as e:
                logger.warning("[Vision] Failed to load face cascade: %s", e)

        # CPU-only facial reflex channel. `mediapipe` is an optional dependency,
        # and the model asset is a ~3.7MB download not shipped in the repo --
        # so this degrades gracefully to "disabled, logged" rather than failing
        # agent startup, matching other optional-capture paths in this file.
        self._facial_reflex_tracker = FacialReflexTracker()
        self._face_landmarker = None
        facial_reflex_enabled = getattr(Config, "FACIAL_REFLEX_ENABLED", True)
        if facial_reflex_enabled and mp_vision is not None:
            if facial_reflex_model_path is not None:
                raw_path = facial_reflex_model_path
            else:
                raw_path = (
                    getattr(Config, "FACIAL_REFLEX_MODEL_PATH", "")
                    or _DEFAULT_FACE_LANDMARKER_PATH
                )
            model_path = Path(raw_path)
            if model_path.exists():
                try:
                    if mp_tasks is not None:
                        base_options = mp_tasks.BaseOptions(
                            model_asset_path=str(model_path)
                        )
                        landmarker_options = mp_vision.FaceLandmarkerOptions(
                            base_options=base_options,
                            output_face_blendshapes=True,
                            num_faces=1,
                            running_mode=mp_vision.RunningMode.IMAGE,
                        )
                        self._face_landmarker = (
                            mp_vision.FaceLandmarker.create_from_options(
                                landmarker_options
                            )
                        )
                        logger.info(
                            "[Vision] Facial reflex channel active (model: %s).",
                            model_path,
                        )
                except Exception as e:
                    logger.warning(
                        "[Vision] Could not load Face Landmarker model at %s: %s",
                        model_path,
                        e,
                    )
            else:
                logger.info(
                    "[Vision] Face Landmarker model not found at %s; facial "
                    "reflex channel disabled (not fatal -- vision continues "
                    "without it).",
                    model_path,
                )
        elif facial_reflex_enabled:
            logger.info(
                "[Vision] mediapipe not installed; facial reflex channel disabled."
            )

    def preflight(self) -> bool:
        """Probe whether this process can actually see anything.

        Capture is host-bound. `mss` needs a real display connection and
        `cv2.VideoCapture(0)` needs a `/dev/video*` node, so inside a Linux
        container neither exists unless the host is also Linux and the X11
        socket plus video device are explicitly passed through. On a Windows or
        macOS host that passthrough is not possible at all -- Docker runs the
        container in a Linux VM that has no access to the host's display or USB
        webcam.

        Without this probe the failure is silent and expensive: ScreenLink
        catches its own error, sets `headless`, and `capture_frame()` returns
        None forever while the process stays happily alive. That is exactly the
        shape of finding E1, where a healthcheck passed because the thing it was
        checking had been stubbed out.
        """
        probe = (
            self.camera.capture_frame()
            if self.source == "camera"
            else self.screen.capture_frame()
        )
        if probe:
            return True

        logger.error(
            "🚫 [Vision] Cannot capture from '%s'. Screen capture needs a display "
            "connection and camera capture needs a /dev/video* node. If this is a "
            "container: run the vision agent on the HOST instead "
            "(`python -m app.vision.agent`), or on a Linux host pass through "
            "`/tmp/.X11-unix` + DISPLAY (screen) or `--device=/dev/video0` (camera). "
            "The agent stays up so the mesh is unaffected, but it is blind.",
            self.source,
        )
        return False

    def _mark_capture_healthy(self):
        """Touch the sentinel the container healthcheck reads.

        The probe must test the real path, not process liveness: `pgrep python`
        succeeds just as readily when every frame comes back None.
        """
        if not self.health_file:
            return
        try:
            with open(self.health_file, "w") as fh:
                fh.write(str(time.time()))
        except OSError as e:
            logger.debug("[Vision] Could not write health sentinel: %s", e)

    async def start(self):
        await self.connect()

        # Subscribe to control signals from main.py
        await self.subscribe(Topics.VISION_CONTROL, self._handle_control)

        # P1-7: track turn boundaries so appraisal can suspend during one.
        # deliver_policy="new", as every other subscription in the mesh
        # does, because these are liveness signals rather than work items:
        # a replayed turn boundary from an hour ago says nothing about
        # whether the LLM is busy *now*. Under the "all" default a fresh
        # durable would redeliver the entire retained chat history -- and
        # chat.output is published once per response chunk -- on every
        # vision restart, leaving vision suspended by a historical
        # chat.input until the watchdog cleared it.
        if Config.VISION_SUSPEND_DURING_TURN:
            await self.subscribe(
                Topics.CHAT_INPUT, self._on_chat_input, deliver_policy="new"
            )
            await self.subscribe(
                Topics.CHAT_OUTPUT, self._on_chat_output, deliver_policy="new"
            )

        self.running = True
        vlm_status = f"VLM={Config.VLM_MODEL}" if self.vlm_enabled else "VLM=disabled"
        self.can_capture = self.preflight()
        sight = "seeing" if self.can_capture else "BLIND (no capture device)"
        logger.info(f"📸 {self.name} started. {vlm_status} | {self.fps} FPS | {sight}")

        self.spawn(self._capture_loop())

    async def _handle_control(self, data: dict):
        """Handle vision source switching"""
        new_source = data.get("source")
        if new_source in ["screen", "camera"]:
            self.source = new_source
            logger.info(f"Vision source switched to: {new_source}")

    async def _on_chat_input(self, data: dict):
        """A turn is starting: suspend VLM appraisal until it ends."""
        self._turn_in_flight = True
        self._turn_started_at = time.time()

    async def _on_chat_output(self, data: dict):
        """`done=True` closes the turn; any other chunk leaves it open."""
        if data.get("done"):
            self._turn_in_flight = False

    def _is_turn_in_flight(self) -> bool:
        """Watchdog: a `done` that never arrives (crash, dropped message)
        must not blind vision forever. Bounded by the same
        LLM_STREAM_MAX_SECONDS a turn is itself allowed to run for."""
        if not self._turn_in_flight:
            return False
        if time.time() - self._turn_started_at > Config.LLM_STREAM_MAX_SECONDS:
            logger.warning(
                "[Vision] Turn-in-flight watchdog fired after %.0fs with no "
                "chat.output done=True; resuming appraisal.",
                Config.LLM_STREAM_MAX_SECONDS,
            )
            self._turn_in_flight = False
            return False
        return True

    async def _capture_loop(self):
        while self.running:
            try:
                start_time = time.time()

                # 1. Capture frame
                link = self.camera if self.source == "camera" else self.screen
                frame = link.capture_frame()

                if frame:
                    if not self.can_capture:
                        # Recovered: a display or camera appeared after startup.
                        logger.info("👁️  [Vision] Capture recovered; the agent can see.")
                        self.can_capture = True
                    self._mark_capture_healthy()

                    await self._process_frame(link, frame)

                # 5. Throttling
                elapsed = time.time() - start_time
                sleep_time = max(0, (1.0 / self.fps) - elapsed)
                await asyncio.sleep(sleep_time)

            except Exception as e:
                logger.error(f"Vision capture error: {e}")
                await asyncio.sleep(1)

    def _local_views(self, link: Any, frame: bytes) -> tuple[Any, str]:
        """(BGR array, base64) for this tick's local consumers, at most one decode."""
        appraising = bool(self.vlm_enabled and self.appraisal)
        reflex = self._face_landmarker is not None and self.source == "camera"
        raw = getattr(link, "last_frame_bgr", None)
        frame_bgr = raw if np is not None and isinstance(raw, np.ndarray) else None
        missing = frame_bgr is None and (appraising or reflex)
        if missing and cv2 is not None and np is not None:
            decoded = cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
            if isinstance(decoded, np.ndarray):
                frame_bgr = decoded
        # Encoded whenever an appraisal could run: one can come due while the
        # reflex is awaited, and it must not be handed an empty image.
        frame_b64 = ""
        if appraising or (reflex and frame_bgr is None):
            frame_b64 = base64.b64encode(frame).decode("utf-8")
        return frame_bgr, frame_b64

    async def _process_frame(self, link: Any, frame: bytes) -> None:
        frame_bgr, frame_b64 = self._local_views(link, frame)

        # Tell the mesh a frame was seen. The pixels stay here (#296): the only
        # subscriber (BrainAgent._on_vision_frame) reads `source`, and a base64
        # JPEG per frame in the file-backed AI_MESSAGES stream would crowd out
        # chat history under its size cap.
        await self.publish(
            Topics.VISION_FRAMES,
            {
                "source": self.source,
                "timestamp": time.time(),
            },
        )

        # Facial reflex first (camera only): runs on every tick without gating
        # on turn-in-flight or VLM interval, and provides a landmark-derived
        # user distance so appraisal skips the Haar cascade on the same frame.
        precomputed_distance: float | None = None
        if self._face_landmarker is not None and self.source == "camera":
            maybe_dist = await self._run_facial_reflex(frame_b64, frame_bgr=frame_bgr)
            if isinstance(maybe_dist, float):
                precomputed_distance = maybe_dist

        # VLM appraisal (rate-limited internally)
        if self.vlm_enabled and self.appraisal:
            await self._run_appraisal(
                frame_b64,
                frame_bgr=frame_bgr,
                precomputed_distance=precomputed_distance,
            )

    def _distance_from_face_width(self, face_width_px: float, img_width: int) -> float:
        """Pinhole camera distance estimate from detected face width in pixels."""
        # Pinhole camera model: face_width_px = (FACE_WIDTH_M * focal_px) / distance_m.
        # FOCAL_PX is calibrated for VISION_FOCAL_REFERENCE_WIDTH_PX (see config.py);
        # scale it to the actual frame width in case this image wasn't resized down to
        # that reference (e.g. a source narrower than the reference, which
        # _compress_frame leaves alone).
        focal_px = Config.VISION_FOCAL_PX * (
            img_width / Config.VISION_FOCAL_REFERENCE_WIDTH_PX
        )
        d = (ASSUMED_FACE_WIDTH_M * focal_px) / face_width_px
        return float(np.clip(d, MIN_DISTANCE_M, MAX_DISTANCE_M))

    def _calculate_user_distance(self, frame_b64: str, frame_bgr: Any = None) -> float:
        if cv2 is None or np is None or self._face_cascade is None:
            logger.debug(
                "OpenCV/NumPy or the face cascade is not available. Bypassing "
                "user distance calculation."
            )
            return 1.0
        try:
            if frame_bgr is not None:
                img = frame_bgr
            else:
                frame_bytes = base64.b64decode(frame_b64)
                nparr = np.frombuffer(frame_bytes, np.uint8)
                img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                if img is None:
                    return 1.0

            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

            faces = self._face_cascade.detectMultiScale(
                gray, HAAR_SCALE_FACTOR, HAAR_MIN_NEIGHBORS
            )
            if len(faces) > 0:
                max_w = max(w for (x, y, w, h) in faces)
                img_width = img.shape[1]
                if max_w > 0 and img_width > 0:
                    return self._distance_from_face_width(max_w, img_width)

            return 1.0
        except Exception as e:
            logger.debug("Failed to calculate user distance: %s", e)
            return 1.0

    async def _run_appraisal(
        self,
        frame_b64: str,
        frame_bgr: Any = None,
        precomputed_distance: float | None = None,
    ):
        """Run VLM appraisal if the interval has elapsed and publish the description."""
        if Config.VISION_SUSPEND_DURING_TURN and self._is_turn_in_flight():
            return
        if not self.appraisal.should_appraise():
            return

        try:
            description = (
                await self.appraisal.appraise(frame_b64, frame_bgr=frame_bgr)
                if frame_bgr is not None
                else await self.appraisal.appraise(frame_b64)
            )
            if description:
                if precomputed_distance is not None:
                    user_distance = precomputed_distance
                elif frame_bgr is not None:
                    # M3-P6: detectMultiScale is a blocking OpenCV call; keep it
                    # off the event loop the way the other three cv2/Qdrant call
                    # sites in this codebase already do.
                    user_distance = await asyncio.to_thread(
                        self._calculate_user_distance, frame_b64, frame_bgr
                    )
                else:
                    user_distance = await asyncio.to_thread(
                        self._calculate_user_distance, frame_b64
                    )
                msg = VisionDescription(
                    description=description,
                    source=self.source,
                    user_distance=user_distance,
                    is_novel=self.appraisal.last_frame_was_novel,
                )
                await self.publish(Topics.VISION_DESCRIPTION, msg.model_dump())
        except Exception as e:
            logger.error(f"[VisionAgent] VLM appraisal publish error: {e}")

    async def _run_facial_reflex(
        self, frame_b64: str, frame_bgr: Any = None
    ) -> float | None:
        """Bucket 13 (voice remediation Phase 3): decode the frame already
        captured this tick, score it against `reflex.py`'s three blendshape
        signals, and publish one `FacialReflexEvent` per onset.

        Unlike `_run_appraisal`, this never checks `_is_turn_in_flight()` --
        the reflex channel's whole reason to exist is catching a smile or a
        flinch *during* a turn, which the VLM path is architecturally too
        slow and too GPU-contended to ever see. `score_blendshapes` itself
        only returns signals for a genuine threshold-crossing onset, so a
        calm face or a `no face detected` frame naturally produces nothing
        to publish rather than needing an explicit early-out here.

        `cv2`/`mp` are guarded independently of each other at import time
        (separate try/except blocks) and independently of `mp_vision`, which
        gates whether `_face_landmarker` gets built at all -- so a landmarker
        existing does not guarantee `cv2`/`mp` imported too (a partial
        install could have mediapipe but not opencv). Without this check
        that combination would still degrade safely via the broad except
        below, just by retrying and failing the decode on every single
        frame; checking once here avoids that repeated, pointless work.
        """
        if cv2 is None or mp is None:
            return None
        try:
            if frame_bgr is not None:
                img = frame_bgr
            else:
                frame_bytes = base64.b64decode(frame_b64)
                nparr = np.frombuffer(frame_bytes, np.uint8)
                img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                if img is None:
                    return None
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

            # Blocking C++ call, same reasoning as detectMultiScale above --
            # keep it off the event loop.
            result = await asyncio.to_thread(self._face_landmarker.detect, mp_image)
            distance: float | None = None
            landmarks = getattr(result, "face_landmarks", None)
            if landmarks is not None:
                if landmarks and np is not None:
                    xs = [lm.x for lm in landmarks[0]]
                    img_width = img.shape[1]
                    face_width_px = (max(xs) - min(xs)) * img_width if xs else 0.0
                    if face_width_px > 0 and img_width > 0:
                        distance = self._distance_from_face_width(
                            face_width_px, img_width
                        )
                    else:
                        distance = 1.0
                else:
                    distance = 1.0

            if not result.face_blendshapes:
                return distance

            blendshapes = {
                category.category_name: category.score
                for category in result.face_blendshapes[0]
            }
            signals = score_blendshapes(
                blendshapes, now=time.time(), tracker=self._facial_reflex_tracker
            )
            for signal in signals:
                event = FacialReflexEvent(
                    name=signal.name,
                    valence_delta=signal.valence_delta,
                    arousal_delta=signal.arousal_delta,
                    dopamine_spike=signal.dopamine_spike,
                    evidence=signal.evidence,
                    source=self.source,
                )
                await self.publish(Topics.VISION_FACIAL_REFLEX, event.model_dump())
            return distance
        except Exception as e:
            logger.warning("[Vision] Facial reflex scoring failed: %s", e)
            return None

    async def stop(self):
        await self._prepare_stop()
        self.running = False
        self.camera.close()
        # P3-4: self.screen (ScreenLink) held an mss display connection with
        # no close() to release it at all until now; self.vlm_client (when
        # VLM_ENABLED) held its own HTTP client, never closed either.
        self.screen.close()
        if self.vlm_client:
            try:
                await self.vlm_client.close()
            except Exception as e:
                logger.warning("[Vision] VLM client close warning: %s", e)
        landmarker = getattr(self, "_face_landmarker", None)
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception as e:
                logger.warning("[Vision] Face Landmarker close warning: %s", e)
        await super().stop()


async def main():
    from app.logging_config import setup_logging

    setup_logging(level=logging.INFO, json_format=getattr(Config, "LOG_JSON", False))

    agent = VisionAgent()
    await agent.start()
    shutdown_trigger = asyncio.Event()
    install_shutdown_signal_handlers(shutdown_trigger)
    await shutdown_trigger.wait()
    await agent.stop()


if __name__ == "__main__":
    asyncio.run(main())
