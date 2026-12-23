// One sheet through ChatGPT in ego-browser: attach the template, paste the prompt, send, wait, save.
// The page changes (the attachment has been listed as template.png, template.webp and template(1).png), so
// when a step fails take a snapshot and adjust.
//
//   sed "s#__JOB_DIR__#/abs/path/art/gen/<job>#g" "$S/scripts/web_chatgpt.mjs" | ego-browser nodejs
//
// Prints one JSON line per stage. The last line has `saved` (the picture is at <job>/raw-chatgpt.png) or
// `stopped` with the reason and what the page said. It never signs in, never retries and never closes
// the space: read the output, then finish the space in a separate script (or hand it off for a sign-in).
const fs = await import("node:fs/promises");
const DIR = "__JOB_DIR__";
const say = (o) => console.log(JSON.stringify(o));

const task = await taskSpace("pixel sheet " + DIR.split("/").pop());
const page = task.page("p1");
await page.goto("https://chatgpt.com/", { timeout: 45000 });
await page.waitForTimeout(4000);
const signedOut = await page.evaluate(() =>
  [...document.querySelectorAll("button, a")].some((b) => /^(log in|로그인|sign up|회원가입)/i.test((b.innerText || "").trim())));
if (signedOut) {
  say({ taskSpaceId: task.spaceId, stopped: "signed out: hand the space off and ask the user to sign in", url: await page.url() });
} else {
  // a job with no template.png is a plain prompt (a background plate): nothing is attached
  const hasTemplate = await fs.access(DIR + "/template.png").then(() => true, () => false);
  if (hasTemplate) {
    await page.setInputFiles('css=input[type=file][accept="image/*"] >> nth=0', [DIR + "/template.png"]);
    await page.waitForTimeout(5000);
  }
  const prompt = (await fs.readFile(DIR + "/prompt.txt", "utf8")).trim();
  await page.click('css=div[contenteditable="true"]', { label: "focus prompt box" });
  await page.keyboard.paste(prompt);
  await page.waitForTimeout(1500);
  const state = await page.evaluate(() => ({
    typed: document.querySelector('div[contenteditable="true"]')?.innerText.length ?? -1,
    attached: [...document.querySelectorAll("button")].some((b) => /template.*\.(png|webp|jpe?g)|제거$|^remove/i.test(b.getAttribute("aria-label") || "")),
    canSend: !!document.querySelector('button[aria-label="보내기"], button[aria-label="Send prompt"], button[data-testid="send-button"]'),
  }));
  say({ taskSpaceId: task.spaceId, ...state, promptLength: prompt.length });
  if (!(state.typed > 200 && (state.attached || !hasTemplate) && state.canSend)) {
    say({ stopped: "the composer is not in the expected state: nothing was sent" });
  } else {
    await page.click('css=button[aria-label="보내기"], button[aria-label="Send prompt"], button[data-testid="send-button"]', { label: "send the sheet request" });
    await page.waitForTimeout(8000);
    say({ sent: true, url: await page.url() });
    const probe = () => page.evaluate(() => {
      const gen = [...document.querySelectorAll("img")].filter((i) => /생성된 이미지|generated image/i.test(i.alt || "") && i.naturalWidth >= 600);
      const g = gen.at(-1);
      const labels = [...document.querySelectorAll("button")].map((b) => b.getAttribute("aria-label") || b.getAttribute("data-testid") || "");
      return {
        size: g ? [g.naturalWidth, g.naturalHeight] : null,
        src: g ? g.currentSrc.slice(-16) : null,
        busy: labels.some((t) => /stop|중지|스트리밍/i.test(t)) || /생성 중|만드는 중|Creating image|Generating/i.test(document.body.innerText),
        text: [...document.querySelectorAll('[data-message-author-role="assistant"]')].map((m) => m.innerText.slice(0, 400)).join(" | "),
      };
    });
    // the picture first appears as a preview that keeps changing: wait until it has been the same three times
    const t0 = Date.now();
    let st, prev = null, same = 0;
    for (let i = 0; i < 50; i++) {
      st = await probe();
      same = st.src && st.src === prev && !st.busy ? same + 1 : 0;
      prev = st.src;
      if (same >= 3 || (!st.busy && !st.src && st.text.length > 40 && i > 5)) break;
      await page.waitForTimeout(5000);
    }
    const waitedSec = Math.round((Date.now() - t0) / 1000);
    if (same < 3) {
      // a limit notice, a refusal or a text-only answer: the caller reads `text` and decides
      say({ stopped: "no finished picture in the answer", waitedSec, url: await page.url(), text: st.text });
    } else {
      const data = await page.evaluate(() => {
        const img = [...document.querySelectorAll("img")].filter((i) => /생성된 이미지|generated image/i.test(i.alt || "")).at(-1);
        const c = document.createElement("canvas");
        c.width = img.naturalWidth;
        c.height = img.naturalHeight;
        c.getContext("2d").drawImage(img, 0, 0);
        return c.toDataURL("image/png");
      });
      await fs.writeFile(DIR + "/raw-chatgpt.png", Buffer.from(data.split(",")[1], "base64"));
      say({ saved: DIR + "/raw-chatgpt.png", size: st.size, waitedSec, url: await page.url() });
    }
  }
}
