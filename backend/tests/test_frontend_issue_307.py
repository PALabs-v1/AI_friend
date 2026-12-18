"""Regression tests for GitHub issue #307 frontend fixes.

`frontend/package.json` ships no JS test runner, so these tests follow
`test_chat_socket_strictmode.py`'s pattern: execute the real frontend JS/JSX
modules under Node (and React 19 + Next's bundled Babel where JSX is used) so
every behavior fix in #307 is verified at runtime and fails without the fix.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
# The render tests also need React and Babel from the frontend install, which
# the backend CI job does not have; the frontend CI job runs this file.
needs_frontend_install = pytest.mark.skipif(
    not (FRONTEND / "node_modules" / "react").exists(),
    reason="needs `npm ci` in frontend/",
)


def _strip_client_imports(path: pathlib.Path) -> str:
    src = path.read_text(encoding="utf-8")
    src = re.sub(r"^'use client';\s*", "", src)
    src = re.sub(r"^import .*?;\s*$", "", src, flags=re.MULTILINE)
    return src


def _run_node(script_path: pathlib.Path, *, env: dict[str, str] | None = None) -> dict:
    run_env = dict(os.environ)
    if env:
        run_env.update(env)
    out = subprocess.run(
        ["node", str(script_path)],
        cwd=REPO,
        env=run_env,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    for line in reversed(out.stdout.strip().splitlines()):
        if line.startswith("RESULT:"):
            return json.loads(line[len("RESULT:") :])
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_voice_recorder_resamples_to_22050_uses_worklet_and_cleans_up(tmp_path):
    worklet = FRONTEND / "public" / "pcm-recorder-worklet.js"
    assert worklet.exists()
    assert "registerProcessor('pcm-recorder-processor'" in worklet.read_text(
        encoding="utf-8"
    )

    hook_src = _strip_client_imports(FRONTEND / "hooks" / "useVoiceRecorder.js")
    harness = f"""
const states = [];
const effects = [];
const useState = (init) => [init, (val) => states.push(val)];
const useRef = (init) => ({{ current: init }});
const useCallback = (fn) => fn;
const useEffect = (fn) => effects.push(fn);

let trackedStreams = [];
let trackedContexts = [];
let trackedWorklets = [];
let offlineCalls = [];
let clearedIntervals = [];
let activeIntervalId = 100;

globalThis.window = {{
    AudioContext: class FakeAudioContext {{
        constructor() {{
            this.sampleRate = 48000;
            this.state = 'running';
            this.destination = {{ dest: true }};
            this.closed = false;
            this.audioWorklet = {{
                addModule: async (url) => {{ this.loadedModule = url; }},
            }};
            trackedContexts.push(this);
        }}
        createMediaStreamSource() {{ return {{ disconnect: () => {{ this.sourceDisconnected = true; }}, connect: () => {{}} }}; }}
        createScriptProcessor() {{ throw new Error('deprecated createScriptProcessor must not be called'); }}
        createGain() {{ return {{ gain: {{ value: 1 }}, connect: () => {{}}, disconnect: () => {{}} }}; }}
        async close() {{ this.closed = true; }}
        async resume() {{ this.state = 'running'; }}
    }},
    OfflineAudioContext: class FakeOfflineAudioContext {{
        constructor(channels, length, sampleRate) {{
            this.channels = channels;
            this.length = length;
            this.sampleRate = sampleRate;
            offlineCalls.push({{ channels, length, sampleRate }});
        }}
        createBuffer(ch, len, sr) {{
            const data = new Float32Array(len);
            return {{ getChannelData: () => data }};
        }}
        createBufferSource() {{ return {{ buffer: null, connect: () => {{}}, start: () => {{}} }}; }}
        async startRendering() {{
            const out = new Float32Array(this.length);
            out.fill(0.25);
            return {{ getChannelData: () => out }};
        }}
    }},
}};

globalThis.AudioWorkletNode = class FakeAudioWorkletNode {{
    constructor(_ctx, name) {{
        this.name = name;
        this.port = {{ onmessage: null }};
        this.disconnected = false;
        trackedWorklets.push(this);
    }}
    connect() {{}}
    disconnect() {{ this.disconnected = true; }}
}};

Object.defineProperty(globalThis, 'navigator', {{
    value: {{
        mediaDevices: {{
            getUserMedia: async () => {{
                const track = {{ stopped: false, stop() {{ this.stopped = true; }} }};
                const stream = {{ getTracks: () => [track] }};
                trackedStreams.push(track);
                return stream;
            }},
        }},
    }},
    configurable: true,
}});

globalThis.Blob = class FakeBlob {{
    constructor(parts, opts) {{
        this.buffer = parts[0];
        this.type = opts.type;
    }}
}};
globalThis.setInterval = () => ++activeIntervalId;
globalThis.clearInterval = (id) => clearedIntervals.push(id);

{hook_src}

const recorder = useVoiceRecorder();
const unmountCleanup = effects[0]();

// Double start must clean up the first session without leaking tracks/contexts/intervals
await recorder.start();
await recorder.start();
const cleanedAfterDoubleStart = {{
    firstTrackStopped: trackedStreams[0].stopped,
    firstContextClosed: trackedContexts[0].closed,
    firstWorkletDisconnected: trackedWorklets[0].disconnected,
    firstIntervalCleared: clearedIntervals.includes(101),
}};

// Emit 48000 Hz samples (~0.1s = 4800 samples) into the second worklet
trackedWorklets[1].port.onmessage({{ data: new Float32Array(4800).fill(0.2) }});
const stopped = await recorder.stop();
const wavView = new DataView(stopped.blob.buffer);
const wavSampleRate = wavView.getUint32(24, true);

// Start a third time, then invoke unmount cleanup directly
await recorder.start();
unmountCleanup();

console.log(JSON.stringify({{
    loadedModule: trackedContexts[1].loadedModule,
    workletName: trackedWorklets[1].name,
    offlineSampleRate: offlineCalls[0].sampleRate,
    offlineLength: offlineCalls[0].length,
    stoppedSampleRate: stopped.sampleRate,
    wavSampleRate,
    cleanedAfterDoubleStart,
    unmountTrackStopped: trackedStreams[2].stopped,
    unmountContextClosed: trackedContexts[2].closed,
    unmountIntervalCleared: clearedIntervals.includes(103),
}}));
"""
    script = tmp_path / "voice_recorder.mjs"
    script.write_text(harness, encoding="utf-8")
    result = _run_node(script)

    assert result["loadedModule"] == "/pcm-recorder-worklet.js"
    assert result["workletName"] == "pcm-recorder-processor"
    assert result["offlineSampleRate"] == 22050
    assert result["offlineLength"] == 2205
    assert result["stoppedSampleRate"] == 22050
    assert result["wavSampleRate"] == 22050
    assert result["cleanedAfterDoubleStart"] == {
        "firstTrackStopped": True,
        "firstContextClosed": True,
        "firstWorkletDisconnected": True,
        "firstIntervalCleared": True,
    }
    assert result["unmountTrackStopped"] is True
    assert result["unmountContextClosed"] is True
    assert result["unmountIntervalCleared"] is True


def test_webrtc_voice_url_override_barge_in_reconnect_devices_playback_and_viseme_ref(
    tmp_path,
):
    hook_src = _strip_client_imports(FRONTEND / "hooks" / "useWebRTCVoice.js")
    harness = f"""
const listeners = {{}};
const effects = [];
let stateValues = {{}};
let stateRenderCount = 0;

const useState = (init) => {{
    const idx = Object.keys(stateValues).length;
    if (!(idx in stateValues)) stateValues[idx] = init;
    return [stateValues[idx], (v) => {{ stateValues[idx] = v; stateRenderCount += 1; }}];
}};
const useRef = (init) => ({{ current: init }});
const useCallback = (fn) => fn;
const useEffect = (fn) => effects.push(fn);

const backendUrl = (p) => `/api/backend${{p}}`;
const RoomEvent = {{
    Connected: 'connected',
    Reconnecting: 'reconnecting',
    Reconnected: 'reconnected',
    Disconnected: 'disconnected',
    AudioPlaybackStatusChanged: 'audioPlaybackChanged',
    MediaDevicesChanged: 'mediaDevicesChanged',
    ActiveDeviceChanged: 'activeDeviceChanged',
    DataReceived: 'dataReceived',
    TrackSubscribed: 'trackSubscribed',
    TrackUnsubscribed: 'trackUnsubscribed',
}};
const ConnectionState = {{
    Disconnected: 'disconnected',
    Connecting: 'connecting',
    Connected: 'connected',
    Reconnecting: 'reconnecting',
}};
const Track = {{ Kind: {{ Audio: 'audio' }}, Source: {{ Microphone: 'microphone' }} }};

const rooms = [];
class Room {{
    static async getLocalDevices(kind) {{
        return [{{ deviceId: `${{kind}}-1`, label: `${{kind}} 1` }}];
    }}
    constructor() {{
        this.handlers = {{}};
        this.state = ConnectionState.Disconnected;
        this.canPlaybackAudio = true;
        this.startAudioCalls = 0;
        this.switchedDevices = [];
        this.localParticipant = {{ publishTrack: async () => {{}} }};
        rooms.push(this);
    }}
    on(ev, fn) {{
        (this.handlers[ev] ||= []).push(fn);
        return this;
    }}
    emit(ev, ...args) {{
        (this.handlers[ev] || []).forEach((fn) => fn(...args));
    }}
    async connect(url) {{
        this.connectedUrl = url;
        this.state = ConnectionState.Connected;
        this.emit(RoomEvent.Connected);
    }}
    async startAudio() {{
        this.startAudioCalls += 1;
        this.canPlaybackAudio = true;
    }}
    async switchActiveDevice(kind, id) {{
        this.switchedDevices.push([kind, id]);
        return true;
    }}
    disconnect() {{
        this.state = ConnectionState.Disconnected;
        this.emit(RoomEvent.Disconnected);
    }}
}}

const createLocalAudioTrack = async () => ({{ isMuted: false, mute: async () => {{}}, unmute: async () => {{}}, stop: () => {{}} }});

globalThis.fetch = async () => ({{
    ok: true,
    json: async () => ({{ token: 'tok', url: 'ws://127.0.0.1:7880' }}),
}});
globalThis.window = {{
    addEventListener: (ev, fn) => (listeners[ev] = fn),
    removeEventListener: () => {{}},
}};
globalThis.document = {{
    body: {{ appendChild: () => {{}} }},
}};

// Inject configured remote LIVEKIT_URL before loading the hook
globalThis.process = {{ env: {{ NEXT_PUBLIC_LIVEKIT_URL: 'ws://192.168.1.50:7880' }} }};

{hook_src}

const api = useWebRTCVoice();
const cleanupRoom = effects[0]();
await new Promise((r) => setTimeout(r, 20));

const room1 = rooms[0];
const connectedUrl = room1.connectedUrl;

// TrackSubscribed on silent initial ai-voice track must NOT set 'speaking'
const el1 = {{ dataset: {{}}, style: {{}}, remove() {{ this.removed = true; }} }};
const track1 = {{ sid: 't1', kind: 'audio', attach: () => el1, detach: () => [el1] }};
room1.emit(RoomEvent.TrackSubscribed, track1);
const stateAfterSubscribe = stateValues[2];

// Viseme updates mutate visemeRef without incrementing React stateRenderCount
const rendersBeforeViseme = stateRenderCount;
const encode = (obj) => new TextEncoder().encode(JSON.stringify(obj));
room1.emit(RoomEvent.DataReceived, encode({{ target_level: 0.72, viseme_id: 'AH' }}), null, null, 'visemes');
const stateDuringSpeech = stateValues[2];
const visemeAfterFirst = api.visemeRef.current;
const rendersAfterFirstViseme = stateRenderCount;
room1.emit(RoomEvent.DataReceived, encode({{ target_level: 0.85, viseme_id: 'O' }}), null, null, 'visemes');
const visemeAfterSecond = api.visemeRef.current;
const rendersAfterSecondViseme = stateRenderCount;

// Barge-in track rotation: new track subscribes, old track unsubscribes -> speaking stays active
const el2 = {{ dataset: {{}}, style: {{}}, remove() {{ this.removed = true; }} }};
const track2 = {{ sid: 't2', kind: 'audio', attach: () => el2, detach: () => [el2] }};
room1.emit(RoomEvent.TrackSubscribed, track2);
room1.emit(RoomEvent.TrackUnsubscribed, track1);
const stateAfterBargeInRotation = stateValues[2];
const visemeAfterBargeInRotation = api.visemeRef.current;

// AudioPlaybackStatusChanged & switchAudioDevice
room1.canPlaybackAudio = false;
room1.emit(RoomEvent.AudioPlaybackStatusChanged);
const playbackBlocked = stateValues[3];
await api.enableAudioPlayback();
const playbackResumed = stateValues[3];
await api.switchAudioDevice('audioinput', 'mic-2');

// Disconnected schedules reconnect when subscriber is still mounted
const scheduledDelays = [];
const realSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms) => {{ scheduledDelays.push(ms); return realSetTimeout(fn, 1); }};
room1.state = ConnectionState.Disconnected;
room1.emit(RoomEvent.Disconnected);
await new Promise((r) => realSetTimeout(r, 30));
const reconnectedRooms = rooms.length;
globalThis.setTimeout = realSetTimeout;

// Teardown prevents further reconnects
const roomsBeforeTeardown = rooms.length;
cleanupRoom();
await new Promise((r) => setTimeout(r, 1100));

console.log('RESULT:' + JSON.stringify({{
    connectedUrl,
    stateAfterSubscribe,
    stateDuringSpeech,
    visemeAfterFirst,
    visemeAfterSecond,
    noRerenderOnSecondViseme: rendersAfterSecondViseme === rendersAfterFirstViseme && rendersAfterFirstViseme === rendersBeforeViseme + 1,
    stateAfterBargeInRotation,
    visemeAfterBargeInRotation,
    playbackBlocked,
    playbackResumed,
    switchedDevices: room1.switchedDevices,
    reconnectScheduled: scheduledDelays.length > 0,
    reconnectedRooms,
    noReconnectAfterTeardown: rooms.length === roomsBeforeTeardown,
}}));
"""
    script = tmp_path / "webrtc.mjs"
    script.write_text(harness, encoding="utf-8")
    result = _run_node(script)

    assert result["connectedUrl"] == "ws://192.168.1.50:7880"
    assert result["stateAfterSubscribe"] == "listening"
    assert result["stateDuringSpeech"] == "speaking"
    assert result["visemeAfterFirst"] == pytest.approx(0.72)
    assert result["visemeAfterSecond"] == pytest.approx(0.85)
    assert result["noRerenderOnSecondViseme"] is True
    assert result["stateAfterBargeInRotation"] == "speaking"
    assert result["visemeAfterBargeInRotation"] == pytest.approx(0.85)
    assert result["playbackBlocked"] is False
    assert result["playbackResumed"] is True
    assert result["switchedDevices"] == [["audioinput", "mic-2"]]
    assert result["reconnectScheduled"] is True
    assert result["reconnectedRooms"] >= 2
    assert result["noReconnectAfterTeardown"] is True


def test_chat_socket_punctuation_unique_keys_spoken_prompts_and_jitter(tmp_path):
    hook_src = _strip_client_imports(FRONTEND / "hooks" / "useChatSocket.js")
    harness = f"""
let messages = [];
const useState = (init) => [init, (updater) => {{
    messages = typeof updater === 'function' ? updater(messages) : updater;
}}];
const useRef = (init) => ({{ current: init }});
const useCallback = (fn) => fn;
const useEffect = () => {{}};
const backendWsUrl = async () => 'ws://localhost:8000/api/chat/ws';

{hook_src}

// 1. Punctuation & contraction concatenation
let list = [];
list = mergeChatOutput(list, {{ turn_id: 't1', content: 'Hello', done: false }});
list = mergeChatOutput(list, {{ turn_id: 't1', content: ',', done: false }});
list = mergeChatOutput(list, {{ turn_id: 't1', content: 'world!', done: false }});
list = mergeChatOutput(list, {{ turn_id: 't1', content: 'Don', done: false }});
list = mergeChatOutput(list, {{ turn_id: 't1', content: "'t", done: false }});
list = mergeChatOutput(list, {{ turn_id: 't1', content: 'stop.', done: false }});

// 2. Spoken user prompts & deduplication
list = mergeChatOutput(list, {{ role: 'user', turn_id: 'utt-1', content: 'spoken hi', done: true }});
list = mergeChatOutput(list, {{ role: 'user', turn_id: 'utt-1', content: 'spoken hi', done: true }});

// 3. Same-millisecond keys never collide
const realNow = Date.now;
Date.now = () => 1700000000000;
const u1 = mergeChatOutput([], {{ content: 'a', done: true }})[0].turnId;
const u2 = mergeChatOutput([], {{ content: 'b', done: true }})[0].turnId;
Date.now = realNow;

// 4. Jitter changes delay between random bounds [0.5 * base, base]
const dMin = computeReconnectDelay(1, () => 0);
const dMax = computeReconnectDelay(1, () => 1);

console.log(JSON.stringify({{
    friendText: list[0].content,
    userCount: list.filter((m) => m.role === 'user').length,
    userContent: list.find((m) => m.role === 'user')?.content,
    uniqueTurnIds: u1 !== u2,
    dMin,
    dMax,
}}));
"""
    script = tmp_path / "chat_socket.mjs"
    script.write_text(harness, encoding="utf-8")
    result = _run_node(script)

    assert result["friendText"] == "Hello, world! Don't stop."
    assert result["userCount"] == 1
    assert result["userContent"] == "spoken hi"
    assert result["uniqueTurnIds"] is True
    assert result["dMin"] == 1000
    assert result["dMax"] == 2000


def test_api_error_formats_structured_fastapi_detail(tmp_path):
    api_path = FRONTEND / "lib" / "api.js"
    harness = f"""
import {{ ApiError }} from {json.dumps(api_path.as_uri())};

const structured = new ApiError(422, {{
    message: 'Clip failed validation; nothing was saved.',
    problems: ['only 1.0s long (minimum 3s)'],
}});
const pydantic = new ApiError(422, [
    {{ loc: ['body', 'transcript'], msg: 'Field required' }},
]);
const plain = new ApiError(404, 'Not found');

console.log(JSON.stringify({{
    structuredMsg: structured.message,
    pydanticMsg: pydantic.message,
    plainMsg: plain.message,
}}));
"""
    script = tmp_path / "api_error.mjs"
    script.write_text(harness, encoding="utf-8")
    result = _run_node(script)

    assert (
        result["structuredMsg"]
        == "Clip failed validation; nothing was saved. (only 1.0s long (minimum 3s))"
    )
    assert "{" not in result["structuredMsg"]
    assert result["pydanticMsg"] == "transcript: Field required"
    assert result["plainMsg"] == "Not found"


@needs_frontend_install
def test_done_step_renders_error_and_onboarding_resets_force_overwrite(tmp_path):
    done_jsx = (FRONTEND / "components" / "onboarding" / "DoneStep.jsx").read_text(
        encoding="utf-8"
    )
    ui_jsx = (FRONTEND / "components" / "ui.jsx").read_text(encoding="utf-8")
    onboarding_src = (FRONTEND / "app" / "onboarding" / "page.js").read_text(
        encoding="utf-8"
    )

    babel_path = (
        FRONTEND / "node_modules" / "next" / "dist" / "compiled" / "babel" / "bundle.js"
    )
    react_path = FRONTEND / "node_modules" / "react"
    rds_path = FRONTEND / "node_modules" / "react-dom" / "server"

    harness = f"""
const {{ createRequire }} = await import('node:module');
const require = createRequire(import.meta.url);
const babel = require({json.dumps(str(babel_path))});
const React = require({json.dumps(str(react_path))});
const ReactDOMServer = require({json.dumps(str(rds_path))});

const transpile = (code) => babel.core().transformSync(code, {{
    presets: [[babel.presetReact(), {{ runtime: 'classic' }}]],
}}).code;

const uiCode = transpile({json.dumps(ui_jsx)}
    .replace(/^'use client';\\s*/m, '')
    .replace(/export function /g, 'function '));
const uiExports = new Function('React', uiCode + '; return {{ Heading, Card, PrimaryButton, ErrorBanner }};')(React);

const doneCode = transpile({json.dumps(done_jsx)}
    .replace(/^'use client';\\s*/m, '')
    .replace(/^import .*?;\\s*$/gm, '')
    .replace('export default function DoneStep', 'function DoneStep'));
const DoneStep = new Function(
    'React', 'Heading', 'Card', 'PrimaryButton', 'ErrorBanner',
    doneCode + '; return DoneStep;'
)(React, uiExports.Heading, uiExports.Card, uiExports.PrimaryButton, uiExports.ErrorBanner);

const htmlWithError = ReactDOMServer.renderToStaticMarkup(
    React.createElement(DoneStep, {{ name: 'Nova', voiceSaved: false, error: 'Voice upload failed (422)' }})
);

// Drive OnboardingPage directly with a minimal hook harness
let hookIndex = 0;
const hookState = [];
const MiniReact = {{
    ...React,
    createElement: (type, props, ...children) => ({{ type, props: props || {{}}, children }}),
}};
const useState = (init) => {{
    const idx = hookIndex++;
    if (!(idx in hookState)) hookState[idx] = init;
    return [hookState[idx], (v) => {{ hookState[idx] = typeof v === 'function' ? v(hookState[idx]) : v; }}];
}};
class ApiError extends Error {{
    constructor(status, detail) {{ super(detail); this.status = status; }}
}}
const commitCalls = [];
let failNextCommit409 = true;
let failVoiceCommit = true;
const apiPostJson = async (path, body) => {{
    if (path === '/api/persona/compile') {{
        return {{ profile: {{ name: 'Nova' }}, biography_markdown: 'bio' }};
    }}
    if (path === '/api/persona/commit') {{
        commitCalls.push(body);
        if (failNextCommit409) {{
            failNextCommit409 = false;
            throw new ApiError(409, 'exists');
        }}
        return {{ status: 'saved' }};
    }}
}};
const apiPostForm = async () => {{
    if (failVoiceCommit) throw new Error('disk full');
    return {{ status: 'saved' }};
}};
globalThis.FormData = class {{ append() {{}} }};
const StepIndicator = () => null;
const DescribeStep = 'DescribeStep';
const PreviewStep = 'PreviewStep';
const VoiceStep = 'VoiceStep';

const pageCode = transpile({json.dumps(onboarding_src)}
    .replace(/^'use client';\\s*/m, '')
    .replace(/^import .*?;\\s*$/gm, '')
    .replace('export default function OnboardingPage', 'function OnboardingPage'));
const OnboardingPage = new Function(
    'React', 'useState', 'StepIndicator', 'DescribeStep', 'PreviewStep', 'VoiceStep', 'DoneStep', 'apiPostJson', 'apiPostForm', 'ApiError',
    pageCode + '; return OnboardingPage;'
)(MiniReact, useState, StepIndicator, DescribeStep, PreviewStep, VoiceStep, DoneStep, apiPostJson, apiPostForm, ApiError);

const renderPage = () => {{
    hookIndex = 0;
    return OnboardingPage();
}};
const findNode = (tree, type) => {{
    if (!tree || typeof tree !== 'object') return null;
    if (tree.type === type) return tree;
    for (const c of tree.children || []) {{
        const hit = findNode(c, type);
        if (hit) return hit;
    }}
    return null;
}};

await findNode(renderPage(), DescribeStep).props.onSubmit('blunt friend');
findNode(renderPage(), PreviewStep).props.onContinue();
await findNode(renderPage(), VoiceStep).props.onContinue({{ blob: 'b', transcript: 'hi' }}); // 409 sets forceOverwrite=true
await findNode(renderPage(), VoiceStep).props.onContinue({{ blob: 'b', transcript: 'hi' }}); // commits persona, voice fails -> DoneStep
const doneProps = findNode(renderPage(), DoneStep).props;

// Now verify editing description / recompiling resets forceOverwrite back to false
hookState[0] = 'preview';
findNode(renderPage(), PreviewStep).props.onEditDescription();
await findNode(renderPage(), DescribeStep).props.onSubmit('updated friend');
findNode(renderPage(), PreviewStep).props.onContinue();
await findNode(renderPage(), VoiceStep).props.onContinue(null);

console.log(JSON.stringify({{
    htmlWithError,
    doneError: doneProps.error,
    commitForceSequence: commitCalls.map((c) => c.force),
}}));
"""
    script = tmp_path / "done_step.mjs"
    script.write_text(harness, encoding="utf-8")
    result = _run_node(script)

    assert "Voice upload failed (422)" in result["htmlWithError"]
    assert "disk full" in result["doneError"]
    assert result["commitForceSequence"] == [False, True, False]


@needs_frontend_install
def test_assistant_circle_renders_without_svg_blur(tmp_path):
    circle_jsx = (FRONTEND / "components" / "AssistantCircle.jsx").read_text(
        encoding="utf-8"
    )
    babel_path = (
        FRONTEND / "node_modules" / "next" / "dist" / "compiled" / "babel" / "bundle.js"
    )
    react_path = FRONTEND / "node_modules" / "react"
    rds_path = FRONTEND / "node_modules" / "react-dom" / "server"

    harness = f"""
const {{ createRequire }} = await import('node:module');
const require = createRequire(import.meta.url);
const babel = require({json.dumps(str(babel_path))});
const React = require({json.dumps(str(react_path))});
const ReactDOMServer = require({json.dumps(str(rds_path))});

const transpile = (code) => babel.core().transformSync(code, {{
    presets: [[babel.presetReact(), {{ runtime: 'classic' }}]],
}}).code;

const motion = new Proxy({{}}, {{
    get: (_t, tag) => ({{ children, ...props }}) => React.createElement(tag, {{ className: props.className }}, children),
}});
const AnimatePresence = ({{ children }}) => React.createElement(React.Fragment, null, children);
const useMotionValue = (v) => ({{ get: () => v, set: () => {{}} }});
const useTransform = (mv, fn) => fn(mv.get());

const circleCode = transpile({json.dumps(circle_jsx)}
    .replace(/^'use client';\\s*/m, '')
    .replace(/^import .*?;\\s*$/gm, '')
    .replace('export default function AssistantCircle', 'function AssistantCircle'));
const AssistantCircle = new Function(
    'React', 'useEffect', 'useRef', 'motion', 'AnimatePresence', 'useMotionValue', 'useTransform',
    circleCode + '; return AssistantCircle;'
)(React, React.useEffect, React.useRef, motion, AnimatePresence, useMotionValue, useTransform);

const html = ReactDOMServer.renderToStaticMarkup(
    React.createElement(AssistantCircle, {{ state: 'speaking', visemeRef: {{ current: 0.5 }} }})
);
console.log(JSON.stringify({{ html }}));
"""
    script = tmp_path / "circle.mjs"
    script.write_text(harness, encoding="utf-8")
    result = _run_node(script)

    assert "feGaussianBlur" not in result["html"]
    assert "spectral-blur" not in result["html"]
    assert "<filter" not in result["html"]


def test_globals_css_scrollable_and_home_no_auto_getusermedia():
    css = (FRONTEND / "app" / "globals.css").read_text(encoding="utf-8")
    body_block = css.split("body {", 1)[1].split("}", 1)[0]
    assert "overflow: hidden" not in body_block
    assert "'Inter'" not in body_block

    home_src = (FRONTEND / "app" / "page.js").read_text(encoding="utf-8")
    assert "overflow-hidden" in home_src
    # toggleVision must never invoke getUserMedia automatically when switching to camera
    toggle_fn = home_src.split("const toggleVision", 1)[1].split(
        "useEffect(() => {", 1
    )[0]
    assert "getUserMedia" not in toggle_fn
    assert "startWebcamPreview" not in home_src


def test_next_config_csp_and_security_headers(tmp_path):
    cfg_uri = (FRONTEND / "next.config.mjs").as_uri()
    harness = f"""
import cfg from {json.dumps(cfg_uri)};
const entries = await cfg.headers();
const headers = Object.fromEntries(entries[0].headers.map((h) => [h.key, h.value]));
console.log(JSON.stringify(headers));
"""
    script = tmp_path / "next_cfg.mjs"
    script.write_text(harness, encoding="utf-8")

    prod = _run_node(script, env={"NODE_ENV": "production"})
    dev = _run_node(script, env={"NODE_ENV": "development"})

    assert "'unsafe-eval'" not in prod["Content-Security-Policy"]
    assert "'unsafe-eval'" in dev["Content-Security-Policy"]
    assert "grainy-gradients.vercel.app" not in prod["Content-Security-Policy"]
    assert "127.0.0.1:7880" in prod["Content-Security-Policy"]
    assert prod["X-Content-Type-Options"] == "nosniff"
    assert prod["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=(self)" in prod["Permissions-Policy"]
    assert "microphone=(self)" in prod["Permissions-Policy"]
