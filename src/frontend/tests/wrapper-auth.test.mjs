import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readWrapperAuthError } from '../.test-build/wrapper-auth.js';

const guidance = { challengeExpired: 'Sign in again', workerBusy: 'Wrapper is busy' };
const read = body => readWrapperAuthError(new Response(JSON.stringify(body)), 'Login failed', guidance);

test('shows fixed guidance when the pending challenge expired or the worker is busy', async () => {
  assert.equal(await read({ detail: { reason: 'challenge_expired', message: 'secret@example.com' } }), 'Sign in again');
  assert.equal(await read({ detail: { reason: 'worker_busy', message: 'token=secret' } }), 'Wrapper is busy');
});

test('uses the action fallback for failed authentication, raw errors, or malformed responses', async () => {
  for (const detail of ['token=secret', null, [], { reason: 'secret' }, { reason: 'authentication_failed' }, { reason: ['worker_busy'] }]) {
    assert.equal(await read({ detail }), 'Login failed');
  }
  assert.equal(await readWrapperAuthError(new Response('not JSON'), 'Login failed', guidance), 'Login failed');
});
