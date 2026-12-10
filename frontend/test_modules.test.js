import test from 'node:test';
import assert from 'node:assert/strict';
import { average, standardDeviation, pushFeature } from './modules/capture.js';
import { fetchWithTimeout } from './modules/api.js';

test('average() returns correct mean for numbers', () => {
    assert.equal(average([100, 200, 300]), 200);
    assert.equal(average([]), 0);
    assert.equal(average([50]), 50);
});

test('standardDeviation() computes population standard deviation', () => {
    assert.equal(standardDeviation([]), 0);
    assert.equal(standardDeviation([10, 10, 10]), 0);
    // [10, 20] -> avg = 15, diffs = [-5, 5], sqDiffs = [25, 25], avgSq = 25, sqrt = 5
    assert.equal(standardDeviation([10, 20]), 5);
});

test('pushFeature() maintains max window length', () => {
    const times = [];
    const timestamps = [];
    pushFeature(times, timestamps, 10, 2);
    pushFeature(times, timestamps, 20, 2);
    pushFeature(times, timestamps, 30, 2);

    assert.deepEqual(times, [20, 30]);
    assert.equal(timestamps.length, 2);
});

test('fetchWithTimeout() successfully fetches valid URL', async () => {
    // Mock fetch for unit test isolation
    global.fetch = async (url, options) => {
        return {
            ok: true,
            status: 200,
            json: async () => ({ status: "healthy" })
        };
    };

    const res = await fetchWithTimeout("http://127.0.0.1:8000/health", {}, 1000);
    const data = await res.json();
    assert.equal(res.ok, true);
    assert.equal(data.status, "healthy");
});

test('fetchWithTimeout() aborts on timeout', async () => {
    global.fetch = (url, options) => {
        return new Promise((resolve, reject) => {
            options.signal.addEventListener('abort', () => {
                const err = new Error('The operation was aborted');
                err.name = 'AbortError';
                reject(err);
            });
        });
    };

    await assert.rejects(
        async () => {
            await fetchWithTimeout("http://127.0.0.1:8000/slow", {}, 50);
        },
        { name: 'AbortError' }
    );
});

test('windowFeatures() mirrors ml/features.py definitions', async () => {
    const { windowFeatures } = await import('./modules/capture.js');
    const f = windowFeatures([100, 100, 100, 100, 100], [100, 300, 100, 300]);
    assert.equal(f.pause_frequency, 5);          // 2 pauses (>200 ms) per 4 transitions -> 5 per 10
    assert.equal(f.pause_count, 2);
    assert.ok(Math.abs(f.typing_speed_cps - 5 / 1.3) < 1e-9);   // keys / (holds + flights)
    assert.equal(f.std_dwell_time_ms, 0);
    assert.ok(Math.abs(f.std_flight_time_ms - Math.sqrt(40000 / 3)) < 1e-9);  // sample SD (n - 1)
});

test('takePendingKeys() returns raw key timings oldest first, then empties', async () => {
    const { recordKey, takePendingKeys } = await import('./modules/capture.js');
    takePendingKeys();
    recordKey(300, 380);
    recordKey(100, 190);
    const keys = takePendingKeys();
    assert.deepEqual(keys, [{ down: 100, up: 190 }, { down: 300, up: 380 }]);
    assert.equal(keys.some(k => 'key' in k), false, 'no key identity is sent');
    assert.deepEqual(takePendingKeys(), []);
});

test('apiSendFeatures() propagates HTTP status and server detail on error', async () => {
    const { apiSendFeatures } = await import('./modules/api.js');
    global.fetch = async () => ({
        ok: false,
        status: 423,
        json: async () => ({ detail: 'Workstation locked' }),
    });

    await assert.rejects(
        async () => apiSendFeatures({ session_id: 's1', keys: [] }, 'tok'),
        (err) => err.status === 423 && err.message === 'Workstation locked',
    );
});

test('apiVerifyStepUpPhrase() posts two-attempt phrase_attempts payload', async () => {
    const { apiVerifyStepUpPhrase } = await import('./modules/api.js');
    let sentBody;
    global.fetch = async (url, options) => {
        sentBody = JSON.parse(options.body);
        return {
            ok: true,
            status: 200,
            json: async () => ({ status: 'success', security_state: 'NORMAL' }),
        };
    };

    const attempts = [[{ key: 't', down: 100, up: 190 }], [{ key: 't', down: 300, up: 390 }]];
    const res = await apiVerifyStepUpPhrase('s1', attempts, 'tok');
    assert.equal(res.security_state, 'NORMAL');
    assert.deepEqual(sentBody, { session_id: 's1', phrase_attempts: attempts });
});

test('apiVerifyStepUpPhrase() resolves flagged proctor-review responses cleanly', async () => {
    const { apiVerifyStepUpPhrase } = await import('./modules/api.js');
    global.fetch = async () => ({
        ok: true,
        status: 200,
        json: async () => ({ status: 'flagged', security_state: 'HIGH_RISK', flagged_for_proctor: true }),
    });

    const attempts = [[{ key: 't', down: 100, up: 190 }], [{ key: 't', down: 300, up: 390 }]];
    const res = await apiVerifyStepUpPhrase('s1', attempts, 'tok');
    assert.equal(res.status, 'flagged');
    assert.equal(res.security_state, 'HIGH_RISK');
    assert.equal(res.flagged_for_proctor, true);
});
