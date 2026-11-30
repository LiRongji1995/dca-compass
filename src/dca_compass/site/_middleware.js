// Password gate for the DCA Compass private page (Cloudflare Pages Functions), adapted from LongMai.
// Every request needs a cookie derived from the SITE_PASSWORD secret; without the secret the site stays closed.
const COOKIE = "dca_auth";
const MAX_AGE = 60 * 60 * 24 * 30;
const HEADERS = {
  "content-type": "text/html; charset=utf-8",
  "cache-control": "no-store",
  "x-robots-tag": "noindex, nofollow",
  "referrer-policy": "no-referrer",
};

async function token(secret) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode("dca-compass-site-v1"));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function same(a, b) {
  if (a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

function escape(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function safePath(p) {
  return typeof p === "string" && p.startsWith("/") && !p.startsWith("//") && !p.startsWith("/\\") ? p : "/";
}

function login(message, status, back) {
  const body = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<meta name="color-scheme" content="light dark"><title>DCA Compass</title><style>
:root{color-scheme:light dark;--bg:#f5f5f7;--card:#fff;--fill:#f2f2f5;--line:rgba(0,0,0,.12);--fg:#1d1d1f;--dim:#6e6e73;
--accent:#0071e3;--up:#2a78d6;--bad:#d70015;--bad-t:rgba(255,59,48,.10);--shadow:0 1px 2px rgba(0,0,0,.04),0 6px 24px rgba(0,0,0,.06)}
@media (prefers-color-scheme:dark){:root{--bg:#000;--card:#1c1c1e;--fill:#2c2c2e;--line:rgba(255,255,255,.16);--fg:#f5f5f7;
--dim:#98989d;--accent:#2997ff;--up:#3987e5;--bad:#ff7a72;--bad-t:rgba(255,69,58,.18);--shadow:none}}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;
padding:24px 16px;background:var(--bg);color:var(--fg);-webkit-font-smoothing:antialiased;
font:15px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
form{width:min(360px,100%);background:var(--card);border-radius:20px;padding:30px 26px 26px;box-shadow:var(--shadow)}
.brand{display:flex;align-items:center;gap:10px;font-size:26px;font-weight:700;letter-spacing:.01em;margin:0}
.dot{width:10px;height:10px;border-radius:50%;background:var(--up)}
.sub{color:var(--dim);font-size:14px;margin:6px 0 22px}
.err{color:var(--bad);background:var(--bad-t);border-radius:10px;padding:8px 12px;font-size:14px;margin:0 0 14px}
input{width:100%;font:inherit;font-size:17px;padding:12px 14px;margin:0 0 12px;color:var(--fg);background:var(--fill);
border:1px solid transparent;border-radius:12px;outline:none}
input:focus{border-color:var(--accent);background:var(--card)}
button{width:100%;font:inherit;font-size:17px;font-weight:600;padding:12px;border:0;border-radius:12px;background:var(--accent);
color:#fff;cursor:pointer}button:active{opacity:.85}
.foot{color:var(--dim);font-size:12px;text-align:center}</style></head><body>
<form method="post" action="/__login"><h1 class="brand"><span class="dot"></span>DCA Compass</h1>
<p class="sub">私有页面，输入密码查看</p>${message ? `<p class="err">${escape(message)}</p>` : ""}
<input type="password" name="password" placeholder="密码" aria-label="密码" autocomplete="current-password" autofocus required>
<input type="hidden" name="next" value="${escape(safePath(back))}"><button type="submit">进入</button></form>
<p class="foot">仅为提示，不构成交易建议</p></body></html>`;
  return new Response(body, { status, headers: HEADERS });
}

export async function onRequest(context) {
  const { request, env, next } = context;
  const secret = env.SITE_PASSWORD;
  if (!secret || secret.length < 16) {
    return new Response("站点未设置密码，暂不开放。", { status: 503, headers: HEADERS });
  }
  const url = new URL(request.url);
  const good = await token(secret);

  if (url.pathname === "/__login" && request.method === "POST") {
    const form = await request.formData();
    const back = safePath(String(form.get("next") || "/"));
    if (same(String(form.get("password") || ""), secret)) {
      return new Response(null, {
        status: 303,
        headers: {
          location: back,
          "set-cookie": `${COOKIE}=${good}; Path=/; Max-Age=${MAX_AGE}; HttpOnly; Secure; SameSite=Lax`,
          "cache-control": "no-store",
        },
      });
    }
    return login("密码不对。", 401, back);
  }
  if (url.pathname === "/__logout") {
    return new Response(null, {
      status: 303,
      headers: { location: "/", "set-cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax` },
    });
  }

  const cookies = Object.fromEntries((request.headers.get("cookie") || "").split(";").map((c) => {
    const i = c.indexOf("=");
    return i < 0 ? [c.trim(), ""] : [c.slice(0, i).trim(), c.slice(i + 1).trim()];
  }));
  if (cookies[COOKIE] && same(cookies[COOKIE], good)) {
    const response = await next();
    const out = new Response(response.body, response);
    out.headers.set("cache-control", "private, no-store");
    return out;
  }
  return login("", 401, url.pathname + url.search);
}
