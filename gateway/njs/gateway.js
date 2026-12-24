const FAILURE_THRESHOLD = 3;
const COOLDOWN_MS = 15000;

function sendJson(r, status, obj) {
    r.headersOut['Content-Type'] = 'application/json';
    r.return(status, JSON.stringify(obj, null, 2));
}

function parseJsonBody(r) {
    const contentType = (r.headersIn['Content-Type'] || '').toLowerCase();
    if (!contentType.includes('application/json')) {
        return {
            ok: false,
            error: "Header 'Content-Type: application/json' is required"
        };
    }

    const raw = r.requestText;
    if (!raw || raw.trim() === '') {
        return { ok: false, error: 'Request body cannot be empty' };
    }

    try {
        const parsed = JSON.parse(raw);
        if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
            return { ok: false, error: 'Request body must be a JSON object' };
        }
        return { ok: true, data: parsed };
    } catch (e) {
        return { ok: false, error: 'Malformed JSON body' };
    }
}

function getCbRecord(service) {
    const raw = ngx.shared.cb_state.get(service);
    if (!raw) {
        return { state: 'CLOSED', failures: 0, openedAt: 0 };
    }
    try {
        return JSON.parse(raw);
    } catch (e) {
        return { state: 'CLOSED', failures: 0, openedAt: 0 };
    }
}

function setCbRecord(service, record) {
    ngx.shared.cb_state.set(service, JSON.stringify(record));
}

async function callWithCircuitBreaker(r, serviceName, internalUri) {
    const now = Date.now();
    let cb = getCbRecord(serviceName);

    // 1. Check if Circuit is OPEN
    if (cb.state === 'OPEN') {
        const elapsed = now - cb.openedAt;
        if (elapsed < COOLDOWN_MS) {
            const retryAfter = Math.ceil((COOLDOWN_MS - elapsed) / 1000);
            r.headersOut['Retry-After'] = String(retryAfter);
            r.headersOut['X-Circuit-Breaker'] = 'OPEN';
            sendJson(r, 503, {
                error: 'Service Unavailable (Circuit Breaker OPEN)',
                service: serviceName,
                circuit_breaker: 'OPEN',
                retry_after_seconds: retryAfter,
                message: 'Upstream failed repeatedly. Requests are short-circuited to prevent cascading failure.'
            });
            return;
        }
        // Cooldown expired -> transition to HALF-OPEN for a single probe
        cb.state = 'HALF-OPEN';
        setCbRecord(serviceName, cb);
    }

    // 2. Forward request to upstream via internal proxy location
    const options = {
        method: r.method
    };
    if (r.variables.args) {
        options.args = r.variables.args;
    }
    if (r.method === 'POST' || r.method === 'PUT' || r.method === 'PATCH') {
        options.body = r.requestText || '';
    }

    const reply = await r.subrequest(internalUri, options);

    // 3. Evaluate upstream response for Circuit Breaker state transitions
    if (reply.status >= 500) {
        cb.failures = (cb.failures || 0) + 1;
        if (cb.state === 'HALF-OPEN' || cb.failures >= FAILURE_THRESHOLD) {
            cb.state = 'OPEN';
            cb.openedAt = Date.now();
            setCbRecord(serviceName, cb);
            r.headersOut['X-Circuit-Breaker'] = 'OPEN';
            sendJson(r, 503, {
                error: 'Service Unavailable (Circuit Breaker TRIPPED)',
                service: serviceName,
                circuit_breaker: 'OPEN',
                failures: cb.failures,
                cooldown_seconds: Math.floor(COOLDOWN_MS / 1000),
                upstream_status: reply.status
            });
            return;
        }

        setCbRecord(serviceName, cb);
        r.headersOut['X-Circuit-Breaker'] = cb.state;
        sendJson(r, 503, {
            error: 'Upstream Service Failure',
            service: serviceName,
            circuit_breaker: cb.state,
            failures: cb.failures,
            threshold: FAILURE_THRESHOLD,
            upstream_status: reply.status
        });
        return;
    }

    // Success -> reset Circuit Breaker to CLOSED
    if (cb.state !== 'CLOSED' || cb.failures > 0) {
        setCbRecord(serviceName, { state: 'CLOSED', failures: 0, openedAt: 0 });
    }

    r.headersOut['X-Circuit-Breaker'] = 'CLOSED';
    if (reply.headersOut['X-Served-By']) {
        r.headersOut['X-Served-By'] = reply.headersOut['X-Served-By'];
    }
    r.headersOut['Content-Type'] = reply.headersOut['Content-Type'] || 'application/json';
    r.return(reply.status, reply.responseText);
}

async function handleLogin(r) {
    if (r.method !== 'POST') {
        sendJson(r, 405, { error: 'Method Not Allowed', allowed: ['POST'] });
        return;
    }

    const parsed = parseJsonBody(r);
    if (!parsed.ok) {
        sendJson(r, 400, { error: 'Request Validation Failed', detail: parsed.error });
        return;
    }

    const body = parsed.data;
    const errors = [];
    if (typeof body.username !== 'string' || body.username.trim() === '') {
        errors.push("'username' must be a non-empty string");
    }
    if (typeof body.password !== 'string' || body.password.trim() === '') {
        errors.push("'password' must be a non-empty string");
    }

    if (errors.length > 0) {
        sendJson(r, 400, { error: 'Request Validation Failed', errors: errors });
        return;
    }

    const reply = await r.subrequest('/_proxy/auth/login', {
        method: 'POST',
        body: r.requestText
    });
    r.headersOut['Content-Type'] = 'application/json';
    r.return(reply.status, reply.responseText);
}

async function handleProducts(r) {
    if (r.method !== 'GET' && r.method !== 'POST') {
        sendJson(r, 405, { error: 'Method Not Allowed', allowed: ['GET', 'POST'] });
        return;
    }

    if (r.method === 'POST') {
        const parsed = parseJsonBody(r);
        if (!parsed.ok) {
            sendJson(r, 400, { error: 'Request Validation Failed', detail: parsed.error });
            return;
        }
        const body = parsed.data;
        const errors = [];
        if (typeof body.name !== 'string' || body.name.trim().length < 2) {
            errors.push("'name' must be a string with at least 2 characters");
        }
        if (typeof body.price !== 'number' || body.price <= 0) {
            errors.push("'price' must be a positive number");
        }
        if (typeof body.stock !== 'number' || !Number.isInteger(body.stock) || body.stock < 0) {
            errors.push("'stock' must be a non-negative integer");
        }
        if (errors.length > 0) {
            sendJson(r, 400, { error: 'Request Validation Failed', errors: errors });
            return;
        }
    }

    const suffix = r.uri.replace(/^\/api\/products/, '');
    await callWithCircuitBreaker(r, 'product-service', '/_proxy/products' + suffix);
}

async function handleOrders(r) {
    if (r.method !== 'GET' && r.method !== 'POST') {
        sendJson(r, 405, { error: 'Method Not Allowed', allowed: ['GET', 'POST'] });
        return;
    }

    if (r.method === 'POST') {
        const parsed = parseJsonBody(r);
        if (!parsed.ok) {
            sendJson(r, 400, { error: 'Request Validation Failed', detail: parsed.error });
            return;
        }
        const body = parsed.data;
        const errors = [];
        if (typeof body.product_id !== 'number' || !Number.isInteger(body.product_id) || body.product_id <= 0) {
            errors.push("'product_id' must be a positive integer");
        }
        if (typeof body.quantity !== 'number' || !Number.isInteger(body.quantity) || body.quantity <= 0) {
            errors.push("'quantity' must be a positive integer");
        }
        if (errors.length > 0) {
            sendJson(r, 400, { error: 'Request Validation Failed', errors: errors });
            return;
        }
    }

    const suffix = r.uri.replace(/^\/api\/orders/, '');
    await callWithCircuitBreaker(r, 'order-service', '/_proxy/orders' + suffix);
}

function getCircuitStatus(r) {
    const services = ['product-service', 'order-service'];
    const result = {};
    const now = Date.now();
    for (let i = 0; i < services.length; i++) {
        const svc = services[i];
        const cb = getCbRecord(svc);
        let remaining = 0;
        if (cb.state === 'OPEN') {
            remaining = Math.max(0, Math.ceil((COOLDOWN_MS - (now - cb.openedAt)) / 1000));
        }
        result[svc] = {
            state: cb.state,
            failures: cb.failures,
            threshold: FAILURE_THRESHOLD,
            cooldown_remaining_seconds: remaining
        };
    }
    sendJson(r, 200, { circuit_breakers: result });
}

export default {
    handleLogin,
    handleProducts,
    handleOrders,
    getCircuitStatus
};
