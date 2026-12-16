/*
 * Embeddable pet store chat. Add one line to any website:
 *
 *   <script src="https://YOUR-SERVER/widget.js" data-title="Happy Paws" data-color="#2F6B4F" defer></script>
 *
 * data-title  name shown at the top of the chat window (optional)
 * data-color  main colour as #RRGGBB (optional)
 *
 * data-lang   "en" or "zh" (optional; follows the page's <html lang> otherwise)
 *
 * Any button on the page can also open the chat, optionally with a first message:
 *   <button data-petchat-open="buy-pet" data-petchat-message="Tell me about Ragdolls">Ask</button>
 * data-petchat-open is "buy-pet", "appointment", or empty for the start screen.
 */
(function () {
  if (window.PetChat) return;
  const script = document.currentScript;
  const origin = new URL(script.src).origin;
  const title = script.dataset.title || 'Chat with us';
  const color = /^#[0-9a-f]{6}$/i.test(script.dataset.color || '') ? script.dataset.color : '#534AB7';

  const TEXT = {
    en: { launch: 'Chat with us', close: 'Close chat' },
    zh: { launch: '在线咨询', close: '关闭聊天' },
  };
  let lang = (script.dataset.lang || document.documentElement.lang || '').toLowerCase().startsWith('zh') ? 'zh' : 'en';

  let iframe = null, ready = false, queued = null, isOpen = false;

  // Shadow DOM keeps the host website's CSS and ours from affecting each other
  const host = document.createElement('div');
  const root = host.attachShadow({ mode: 'open' });
  root.innerHTML = `
    <style>
      *{box-sizing:border-box;font-family:'Segoe UI',system-ui,sans-serif}
      button{cursor:pointer;border:0}
      button:focus-visible{outline:3px solid ${color};outline-offset:3px}
      .launch{position:fixed;right:20px;bottom:20px;z-index:2147483000;display:flex;align-items:center;gap:10px;
        background:${color};color:#fff;border-radius:999px;padding:14px 20px;font-size:15px;font-weight:600;
        box-shadow:0 6px 24px rgba(0,0,0,.22)}
      .panel{position:fixed;right:20px;bottom:20px;z-index:2147483001;width:400px;height:min(680px,calc(100vh - 40px));
        display:none;flex-direction:column;background:#fff;border-radius:18px;overflow:hidden;box-shadow:0 12px 48px rgba(0,0,0,.28)}
      .open .panel{display:flex}
      .open .launch{display:none}
      .bar{display:flex;align-items:center;justify-content:space-between;background:${color};color:#fff;padding:10px 10px 10px 18px;font-size:15px;font-weight:600}
      .close{background:transparent;color:#fff;width:40px;height:40px;border-radius:10px;display:grid;place-items:center}
      .close:hover{background:rgba(255,255,255,.18)}
      .close:focus-visible{outline-color:#fff;outline-offset:-3px}
      .frame{flex:1;min-height:0}
      iframe{width:100%;height:100%;border:0;display:block}
      @media(max-width:480px){.panel{inset:0;width:100%;height:100%;border-radius:0}}
    </style>
    <div class="wrap">
      <button class="launch" aria-haspopup="dialog">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-8 8H4l1.8-3.2A8 8 0 1 1 21 12z"/></svg>
        <span></span>
      </button>
      <div class="panel" role="dialog">
        <div class="bar"><span></span>
          <button class="close" aria-label="Close chat"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
        </div>
        <div class="frame"></div>
      </div>
    </div>`;
  const wrap = root.querySelector('.wrap');
  const launch = root.querySelector('.launch');
  const closeBtn = root.querySelector('.close');
  root.querySelector('.bar span').textContent = title;
  root.querySelector('.panel').setAttribute('aria-label', title);

  function setLang(value) {
    lang = value === 'zh' ? 'zh' : 'en';
    launch.querySelector('span').textContent = TEXT[lang].launch;
    closeBtn.setAttribute('aria-label', TEXT[lang].close);
    if (ready) post({ type: 'petchat:lang', lang: lang });
  }
  setLang(lang);

  function post(msg) { iframe.contentWindow.postMessage(msg, origin); }

  function open(flow, message) {
    if (!iframe) {                      // load the chat only when someone opens it
      iframe = document.createElement('iframe');
      iframe.title = title;
      iframe.allow = 'microphone; autoplay; payment';
      iframe.src = origin + '/widget?color=' + encodeURIComponent(color) + '&lang=' + lang;
      root.querySelector('.frame').appendChild(iframe);
    }
    isOpen = true;
    wrap.classList.add('open');
    closeBtn.focus();
    if (flow) {
      const msg = { type: 'petchat:open', flow: flow, message: message || '' };
      if (ready) post(msg); else queued = msg;
    }
  }

  function close() {
    if (!isOpen) return;
    isOpen = false;
    wrap.classList.remove('open');
    if (ready) post({ type: 'petchat:hidden' });   // stops voice and microphone
    launch.focus();
  }

  window.addEventListener('message', function (e) {
    if (!iframe || e.source !== iframe.contentWindow || e.origin !== origin) return;
    if (e.data && e.data.type === 'petchat:ready') {
      ready = true;
      setLang(lang);                    // in case it changed while loading
      if (queued) { post(queued); queued = null; }
    }
  });
  launch.addEventListener('click', function () { open(); });
  closeBtn.addEventListener('click', close);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
  document.addEventListener('click', function (e) {
    const el = e.target.closest && e.target.closest('[data-petchat-open]');
    if (el) { e.preventDefault(); open(el.dataset.petchatOpen, el.dataset.petchatMessage); }
  });

  function mount() { document.body.appendChild(host); }
  if (document.body) mount(); else document.addEventListener('DOMContentLoaded', mount);
  window.PetChat = { open: open, close: close, setLang: setLang };
})();
