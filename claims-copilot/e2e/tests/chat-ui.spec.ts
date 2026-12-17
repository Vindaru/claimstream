import { test, expect } from '@playwright/test';

// UI tests with the model MOCKED: page.route answers /chat with a fixed reply, so these tests check the page
// (rendering, errors, feedback, safety of output) and never depend on what an LLM says.

const ask = async (page, question: string) => {
  await page.getByRole('textbox', { name: 'Ask a question' }).fill(question);
  await page.getByRole('button', { name: 'Send' }).click();
};

test('shows the answer from /chat and sends the signed-in member id', async ({ page }) => {
  let memberHeader: string | null = null;
  await page.route('**/chat', async (route) => {
    memberHeader = route.request().headers()['x-member-id'];
    await route.fulfill({ json: { answer: 'CLM-5002 is DENIED (DUPLICATE_CLAIM).', tools: ['get_claim'], trace_id: 't-1' } });
  });
  await page.goto('/');
  await ask(page, 'Why was CLM-5002 denied?');
  await expect(page.getByText('You: Why was CLM-5002 denied?')).toBeVisible();
  await expect(page.getByText('CLM-5002 is DENIED (DUPLICATE_CLAIM).')).toBeVisible();
  expect(memberHeader).toBe('M-1001');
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
  let memberHeader = '';
  await page.route('**/chat', async (route) => {
    memberHeader = route.request().headers()['x-member-id'];
    await route.fulfill({ json: { answer: 'ok', tools: [], trace_id: 't' } });
  });
  await page.goto('/');
  await page.getByRole('combobox', { name: 'Member' }).selectOption('M-2002');
  await ask(page, 'Why was CLM-5003 denied?');
  await expect(page.getByText('ok', { exact: true })).toBeVisible();
  expect(memberHeader).toBe('M-2002');
});
