import { test, expect } from '@playwright/test';

// UI tests with the model MOCKED: page.route answers /chat with a fixed reply, so these tests check the page
// (rendering, errors, feedback, safety of output) and never depend on what an LLM says.

const ask = async (page, question: string) => {
  await page.getByRole('textbox', { name: 'Ask a question' }).fill(question);
  await page.getByRole('button', { name: 'Send' }).click();
};

// The member id inside the login token the page sent.
const memberIn = (authorization?: string) =>
  JSON.parse(Buffer.from((authorization ?? '').split('.')[1], 'base64url').toString()).member_id;

test('shows the answer from /chat and sends the signed-in member token', async ({ page }) => {
  let member = '';
  await page.route('**/chat', async (route) => {
    member = memberIn(route.request().headers()['authorization']);
    await route.fulfill({ json: { answer: 'CLM-5002 is DENIED (DUPLICATE_CLAIM).', tools: ['get_claim'], trace_id: 't-1' } });
  });
  await page.goto('/');
  await ask(page, 'Why was CLM-5002 denied?');
  await expect(page.getByText('You: Why was CLM-5002 denied?')).toBeVisible();
  await expect(page.getByText('CLM-5002 is DENIED (DUPLICATE_CLAIM).')).toBeVisible();
  expect(member).toBe('M-1001');
});

test('model output is shown as text, never run as HTML (XSS, threat T-13)', async ({ page }) => {
  await page.route('**/chat', (route) => route.fulfill({
    json: { answer: '<img src=x onerror="window.__xss=1"><b>bold</b>', tools: [], trace_id: 't-2' } }));
  await page.goto('/');
  await ask(page, 'hello');
  await expect(page.getByText('<b>bold</b>', { exact: false })).toBeVisible();
  expect(await page.locator('#log img').count()).toBe(0);
  expect(await page.evaluate(() => (window as any).__xss)).toBeUndefined();
});

test('a server error shows a friendly message', async ({ page }) => {
  await page.route('**/chat', (route) => route.fulfill({ status: 500, body: 'boom' }));
  await page.goto('/');
  await ask(page, 'Status of CLM-5001?');
  await expect(page.getByText('Sorry, something went wrong (500)')).toBeVisible();
});

test('thumbs down sends feedback with the trace id', async ({ page }) => {
  await page.route('**/chat', (route) => route.fulfill({ json: { answer: 'An answer.', tools: [], trace_id: 'trace-42' } }));
  let feedback: any = null;
  await page.route('**/feedback', async (route) => {
    feedback = route.request().postDataJSON();
    await route.fulfill({ json: { stored: true } });
  });
  await page.goto('/');
  await ask(page, 'Status of CLM-5001?');
  await page.getByRole('button', { name: 'Not helpful' }).click();
  await expect(page.getByText('Thanks for the feedback.')).toBeVisible();
  expect(feedback).toMatchObject({ trace_id: 'trace-42', rating: 'down', question: 'Status of CLM-5001?' });
});

test('switching member changes the identity sent', async ({ page }) => {
  let member = '';
  await page.route('**/chat', async (route) => {
    member = memberIn(route.request().headers()['authorization']);
    await route.fulfill({ json: { answer: 'ok', tools: [], trace_id: 't' } });
  });
  await page.goto('/');
  await page.getByRole('combobox', { name: 'Member' }).selectOption('M-2002');
  await ask(page, 'Why was CLM-5003 denied?');
  await expect(page.getByText('ok', { exact: true })).toBeVisible();
  expect(member).toBe('M-2002');
});

test('says so when the server has no demo sign-in', async ({ page }) => {
  await page.route('**/demo-login', (route) => route.fulfill({ status: 404, json: { detail: 'Not Found' } }));
  await page.goto('/');
  await ask(page, 'Status of CLM-5001?');
  await expect(page.getByText('Sign-in is not available on this server.')).toBeVisible();
});

test('rate limited: asks the member to wait', async ({ page }) => {
  await page.route('**/chat', (route) => route.fulfill({ status: 429, json: { detail: 'Too many questions. Please wait a minute.' } }));
  await page.goto('/');
  await ask(page, 'Status of CLM-5001?');
  await expect(page.getByText('Too many questions')).toBeVisible();
});

test('an invite link signs the tester in and hides the member picker', async ({ page }) => {
  let invite = '', auth = '';
  await page.route('**/invite-login', async (route) => {
    invite = route.request().postDataJSON().invite;
    await route.fulfill({ json: { token: 'session-token', member_id: 'M-1001' } });
  });
  await page.route('**/chat', async (route) => {
    auth = route.request().headers()['authorization'];
    await route.fulfill({ json: { answer: 'Hello tester.', tools: [], trace_id: 't' } });
  });
  await page.goto('/#invite=abc.def.ghi');
  await expect(page.getByText('Signed in as sample member M-1001')).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Member' })).toBeHidden();
  await ask(page, 'Status of CLM-5001?');
  await expect(page.getByText('Hello tester.')).toBeVisible();
  expect([invite, auth]).toEqual(['abc.def.ghi', 'Bearer session-token']);
});

test('an invite that no longer works says so', async ({ page }) => {
  await page.route('**/invite-login', (route) => route.fulfill({ status: 401, json: { detail: 'no' } }));
  await page.goto('/#invite=old');
  await expect(page.getByText('This invite link has expired or is not valid.')).toBeVisible();
});

test('bold text is shown as bold, and only bold: other markup stays text', async ({ page }) => {
  await page.route('**/demo-login', (route) => route.fulfill({ json: { token: 't' } }));
  await page.route('**/chat', (route) => route.fulfill({
    json: { answer: 'Code **DUPLICATE_CLAIM** <b>raw</b>', tools: [], trace_id: 't' } }));
  await page.goto('/');
  await ask(page, 'Why?');
  await expect(page.locator('.bot strong')).toHaveText('DUPLICATE_CLAIM');
  await expect(page.locator('.bot')).toHaveText('Code DUPLICATE_CLAIM <b>raw</b>');
});

test('shows that it is working, and keeps one conversation id until the member changes', async ({ page }) => {
  const ids: string[] = [];
  let release = () => {};
  // Made before the page asks anything, so releasing it early works too.
  const firstAnswer = new Promise<void>((done) => { release = done; });
  await page.route('**/demo-login', (route) => route.fulfill({ json: { token: 't' } }));
  await page.route('**/chat', async (route) => {
    ids.push(route.request().postDataJSON().conversation_id);
    if (ids.length === 1) await firstAnswer;
    await route.fulfill({ json: { answer: `Answer ${ids.length}`, tools: [], trace_id: 't' } });
  });
  await page.goto('/');
  await ask(page, 'one');
  await expect(page.getByText('Looking that up')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Send' })).toBeDisabled();
  release();
  await expect(page.getByText('Answer 1')).toBeVisible();
  await expect(page.getByText('Looking that up')).toHaveCount(0);
  await ask(page, 'two');
  await expect(page.getByText('Answer 2')).toBeVisible();
  await page.getByRole('combobox', { name: 'Member' }).selectOption('M-2002');
  await ask(page, 'three');
  await expect(page.getByText('Answer 3')).toBeVisible();
  expect(ids[0]).toBeTruthy();
  expect(ids[1]).toBe(ids[0]);
  expect(ids[2]).not.toBe(ids[0]);
});
