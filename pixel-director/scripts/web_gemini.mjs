// One sheet through Gemini in ego-browser: attach the template, paste the prompt, send, wait, save.
// Worked on 2026-12-18/19; the page changes, so when a step fails take a snapshot and adjust.
//
//   sed "s#__JOB_DIR__#/abs/path/art/gen/<job>#g" "$S/scripts/web_gemini.mjs" | ego-browser nodejs
//
// Prints one JSON line per stage. The last line has `saved` (the picture is at <job>/raw-gemini.png) or
// `stopped` with the reason and what the page said. It never signs in, never retries and never closes
// the space: read the output, then finish the space in a separate script.
const fs = await import("node:fs/promises");
const DIR = "__JOB_DIR__";
const say = (o) => console.log(JSON.stringify(o));

const task = await taskSpace("pixel sheet " + DIR.split("/").pop());
const page = task.page("p1");
await page.goto("https://gemini.google.com/app", { timeout: 45000 });
const ready = await page
  .waitForSelector('css=button[aria-label="업로드 및 도구"]', { state: "visible", timeout: 20000 })
  .then(() => true, () => false);
if (!ready) {
  say({ taskSpaceId: task.spaceId, stopped: "composer not found: signed out, or the page changed", url: await page.url() });
} else {
  await page.click('css=button[aria-label="업로드 및 도구"]', { label: "open upload menu" });
  await page.waitForTimeout(1200);
  await page.click("text=이미지 만들기", { label: "turn on image creation" });
  await page.waitForTimeout(1200);
  await page.setInputFiles('input[type=file][accept^="image/"]', [DIR + "/template.png"]);
  await page.waitForTimeout(4000);
  const prompt = (await fs.readFile(DIR + "/prompt.txt", "utf8")).trim();
  await page.click('loc=role:textbox[name="Gemini 프롬프트 입력"]', { label: "focus prompt box" });
  await page.keyboard.paste(prompt);
  await page.waitForTimeout(1500);
  const state = await page.evaluate(() => ({
    typed: document.querySelector("div.ql-editor")?.innerText.length ?? -1,
    preview: [...document.querySelectorAll("img")].some((i) => /attachment|preview/.test(i.className) && i.naturalWidth >= 500),
    // the page shows image mode in more than one way: the /image address, or a chip that turns it off
    imageMode: location.pathname.startsWith("/image") || [...document.querySelectorAll("button")].some((b) => /이미지 선택 해제/.test(b.getAttribute("aria-label") || "")),
  }));
  say({ taskSpaceId: task.spaceId, ...state, promptLength: prompt.length });
  if (!(state.typed > 200 && state.preview && state.imageMode)) {
    say({ stopped: "the composer is not in the expected state: nothing was sent" });
  } else {
    await page.click('css=button[aria-label="메시지 보내기"]', { label: "send the sheet request" });
    await page.waitForTimeout(6000);
    say({ sent: true, url: await page.url() });
    const t0 = Date.now();
    let st;
    for (let i = 0; i < 46; i++) {                       // about four minutes
      st = await page.evaluate(() => {
        const im = document.querySelector("generated-image img");
        return {
          img: im && im.complete && im.naturalWidth >= 500 ? [im.naturalWidth, im.naturalHeight] : null,
          busy: !!document.querySelector('button[aria-label*="중지"], button[aria-label*="Stop"]'),
          text: [...document.querySelectorAll("model-response")].map((m) => m.innerText.slice(0, 400)).join(" | "),
        };
      });
      if ((st.img && !st.busy) || (!st.busy && st.text.length > 40 && i > 3)) break;
      await page.waitForTimeout(5000);
    }
    const waitedSec = Math.round((Date.now() - t0) / 1000);
    if (!st.img) {
      // a limit notice, a refusal or a text-only answer: the caller reads `text` and decides
      say({ stopped: "no picture in the answer", waitedSec, url: await page.url(), text: st.text });
    } else {
      const data = await page.evaluate(() => {
        const img = document.querySelector("generated-image img");
        const c = document.createElement("canvas");
        c.width = img.naturalWidth;
        c.height = img.naturalHeight;
        c.getContext("2d").drawImage(img, 0, 0);
        return c.toDataURL("image/png");
      });
      await fs.writeFile(DIR + "/raw-gemini.png", Buffer.from(data.split(",")[1], "base64"));
      say({ saved: DIR + "/raw-gemini.png", size: st.img, waitedSec, url: await page.url(), text: st.text.slice(0, 160) });
    }
  }
}
