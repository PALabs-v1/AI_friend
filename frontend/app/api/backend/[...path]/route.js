// Server-side proxy to the FastAPI backend (ANI-12).
//
// The browser used to talk to the backend directly with the access key baked
// into the client bundle (NEXT_PUBLIC_BACKEND_ACCESS_KEY) and sent as `?key=`
// on every URL, so anyone who loaded the page could read it and it landed in
// access logs and browser history. Now the browser calls this route on its own
// origin, and this handler adds the key as a header from a server-only env var.
// The key never reaches client code.
//
// Only the backend paths the UI actually uses are forwarded. Anything else is
// a 404 here, so this route can't be used to reach arbitrary backend surface.

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_INTERNAL_URL =
    process.env.BACKEND_INTERNAL_URL || process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000';
const BACKEND_ACCESS_KEY = process.env.BACKEND_ACCESS_KEY || '';

// Exact paths, or prefixes ending in '/'.
const ALLOWED = [
    'api/persona/',
    'api/memory/',
    'api/voice/',
    'api/friend/',
    'api/chat/ticket',
    'token',
    'vision/toggle',
];

// Request headers worth passing through. Everything else (cookies, auth
// headers, hop-by-hop headers) stays on this side.
const FORWARD_REQUEST_HEADERS = ['content-type', 'accept'];
const FORWARD_RESPONSE_HEADERS = ['content-type', 'content-disposition', 'cache-control'];

export function isAllowedPath(path) {
    if (!path || path.includes('..') || path.includes('//')) return false;
    return ALLOWED.some((entry) => (entry.endsWith('/') ? path.startsWith(entry) : path === entry));
}

async function proxy(request, { params }) {
    const { path: segments = [] } = await params;
    const path = segments.join('/');
    if (!isAllowedPath(path)) {
        return Response.json({ detail: 'Not found' }, { status: 404 });
    }
    if (!BACKEND_ACCESS_KEY) {
        return Response.json(
            { detail: 'BACKEND_ACCESS_KEY is not set on the frontend server.' },
            { status: 503 },
        );
    }

    const incoming = new URL(request.url);
    const target = new URL(path, BACKEND_INTERNAL_URL.endsWith('/') ? BACKEND_INTERNAL_URL : `${BACKEND_INTERNAL_URL}/`);
    target.search = incoming.search;
    target.searchParams.delete('key');

    const headers = new Headers();
    for (const name of FORWARD_REQUEST_HEADERS) {
        const value = request.headers.get(name);
        if (value) headers.set(name, value);
    }
    headers.set('x-backend-key', BACKEND_ACCESS_KEY);

    const init = { method: request.method, headers, redirect: 'manual', cache: 'no-store' };
    if (request.method !== 'GET' && request.method !== 'HEAD') {
        init.body = await request.arrayBuffer();
    }

    let upstream;
    try {
        upstream = await fetch(target, init);
    } catch {
        return Response.json({ detail: 'Backend unreachable' }, { status: 502 });
    }

    const responseHeaders = new Headers();
    for (const name of FORWARD_RESPONSE_HEADERS) {
        const value = upstream.headers.get(name);
        if (value) responseHeaders.set(name, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
