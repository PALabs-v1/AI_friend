// Shared fetch helper for the browser's calls into the backend HTTP surface
// (app/api/persona.py, voice.py, memory.py, ...).
//
// Every HTTP call goes through the Next.js route at /api/backend/*, which
// runs on the server and attaches the backend access key as a header (see
// app/api/backend/[...path]/route.js). The key is never part of the client
// bundle and never appears in a URL (ANI-12).
//
// The chat WebSocket can't go through that route, so it connects straight to
// the backend with a single-use ticket minted through the proxy just before
// the socket opens.

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8000';

export function backendUrl(path) {
    const clean = path.startsWith('/') ? path.slice(1) : path;
    return `/api/backend/${clean}`;
}

export async function backendWsUrl(path) {
    const res = await fetch(backendUrl('/api/chat/ticket'), { method: 'POST' });
    if (!res.ok) {
        throw new ApiError(res.status, 'Could not get a chat ticket');
    }
    const { ticket } = await res.json();
    const url = new URL(path, BACKEND_URL);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    url.searchParams.set('ticket', ticket);
    return url.toString();
}

class ApiError extends Error {
    constructor(status, detail) {
        super(typeof detail === 'string' ? detail : JSON.stringify(detail));
        this.status = status;
        this.detail = detail;
    }
}

async function handle(res) {
    if (!res.ok) {
        let detail = res.statusText;
        try {
            const body = await res.json();
            detail = body.detail ?? detail;
        } catch {
            // Response body wasn't JSON; fall back to the status text above.
        }
        throw new ApiError(res.status, detail);
    }
    const contentType = res.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
        return res.json();
    }
    return res;
}

export async function apiPostJson(path, body) {
    const res = await fetch(backendUrl(path), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
    });
    return handle(res);
}

export async function apiPostForm(path, formData) {
    const res = await fetch(backendUrl(path), { method: 'POST', body: formData });
    return handle(res);
}

export async function apiGet(path) {
    const res = await fetch(backendUrl(path));
    return handle(res);
}

export { ApiError };
