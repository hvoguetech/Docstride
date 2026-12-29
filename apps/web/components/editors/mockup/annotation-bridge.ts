/**
 * Point-and-comment inside a mockup. The mockup runs in a sandboxed iframe with an opaque origin
 * (mockup-frame.tsx), so the page can't reach into it; instead this small script is added to the
 * mockup's HTML and the two sides talk with postMessage:
 *
 *   page → frame   {target:'docstride-mockup', type:'pick'}        start pick mode (crosshair + outline)
 *                  {target:'docstride-mockup', type:'cancel'}      leave pick mode
 *                  {target:'docstride-mockup', type:'pins', pins}  draw numbered pins on commented elements
 *   frame → page   {source:'docstride-mockup', type:'ready'}       loaded — send me my pins
 *                  {source:'docstride-mockup', type:'picked', description, selector}
 *                  {source:'docstride-mockup', type:'cancelled'}   Esc in pick mode
 *                  {source:'docstride-mockup', type:'open', id}    a pin was clicked
 *                  {source:'docstride-mockup', type:'size', height} the content's height (frame sizes to it)
 *
 * The script is passive until told to pick, never reads anything outside the frame, and only sends
 * element descriptions (tag + visible text) and CSS paths. The page checks that each message comes
 * from one of its own mockup iframes before acting on it.
 */

const SCRIPT = `
(function () {
  if (window.__docstrideBridge) return; window.__docstrideBridge = true;
  var picking = false, outline = null, layer = null, pins = [];
  function post(m) { m.source = 'docstride-mockup'; try { parent.postMessage(m, '*'); } catch (e) {} }
  function cssPath(el) {
    var parts = [];
    while (el && el.nodeType === 1 && el !== document.documentElement) {
      var tag = el.tagName.toLowerCase();
      if (el.id && /^[A-Za-z][\\w-]*$/.test(el.id)) { parts.unshift(tag + '#' + el.id); break; }
      var i = 1, s = el; while ((s = s.previousElementSibling)) if (s.tagName === el.tagName) i++;
      parts.unshift(tag + ':nth-of-type(' + i + ')');
      el = el.parentElement;
    }
    return parts.join(' > ');
  }
  function describe(el) {
    var opt = el.tagName === 'SELECT' && el.options && el.options[el.selectedIndex];
    var t = (el.getAttribute('aria-label') || (opt ? opt.text : '') || el.innerText || el.value || el.getAttribute('placeholder') || el.getAttribute('alt') || el.getAttribute('title') || '');
    t = String(t).replace(/\\s+/g, ' ').trim();
    if (t.length > 60) t = t.slice(0, 59) + '\\u2026';
    return el.tagName.toLowerCase() + (t ? ' "' + t.replace(/"/g, "'") + '"' : '');
  }
  function ui(el) { return el && (el === outline || el === layer || (layer && layer.contains(el))); }
  function ensureOutline() {
    if (outline) return outline;
    outline = document.createElement('div');
    outline.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483646;border:2px solid #4f46e5;background:rgba(79,70,229,.08);border-radius:3px;transition:all .05s;display:none';
    document.documentElement.appendChild(outline);
    return outline;
  }
  function show(el) {
    var o = ensureOutline(), r = el.getBoundingClientRect();
    o.style.display = 'block'; o.style.left = r.left - 2 + 'px'; o.style.top = r.top - 2 + 'px';
    o.style.width = r.width + 4 + 'px'; o.style.height = r.height + 4 + 'px';
  }
  function stopPicking(notify) {
    picking = false; document.documentElement.style.cursor = '';
    if (outline) outline.style.display = 'none';
    if (notify) post({ type: 'cancelled' });
  }
  document.addEventListener('mousemove', function (e) {
    if (!picking || ui(e.target)) return;
    if (e.target && e.target.nodeType === 1 && e.target !== document.documentElement) show(e.target);
  }, true);
  // Pick on pointerdown, not click: a <select> opens (and a link or button acts) before any click
  // arrives. The rest of that gesture (mousedown / mouseup / click) is swallowed so the mockup doesn't
  // react to the click that picked it.
  var swallowUntil = 0;
  function swallow(e) {
    if (Date.now() > swallowUntil) return;
    e.preventDefault(); e.stopPropagation();
    if (e.type === 'click') swallowUntil = 0;
  }
  document.addEventListener('pointerdown', function (e) {
    if (!picking || ui(e.target)) return;
    e.preventDefault(); e.stopPropagation();
    swallowUntil = Date.now() + 1000;
    var el = e.target; stopPicking(false);
    if (!el || el.nodeType !== 1 || el === document.documentElement) return;
    post({ type: 'picked', description: describe(el), selector: cssPath(el) });
  }, true);
  ['mousedown', 'mouseup', 'click'].forEach(function (t) { document.addEventListener(t, swallow, true); });
  document.addEventListener('keydown', function (e) { if (picking && e.key === 'Escape') { e.preventDefault(); stopPicking(true); } }, true);
  function drawPins() {
    if (!layer) {
      layer = document.createElement('div');
      layer.style.cssText = 'position:absolute;left:0;top:0;width:0;height:0;z-index:2147483645';
      document.documentElement.appendChild(layer);
    }
    layer.innerHTML = '';
    pins.forEach(function (p) {
      var el = null; try { el = document.querySelector(p.selector); } catch (e) {}
      if (!el) return;
      var r = el.getBoundingClientRect();
      var b = document.createElement('button');
      b.type = 'button'; b.textContent = String(p.n); b.title = 'Open comment ' + p.n;
      var bg = p.pending ? '#ffffff' : (p.resolved ? '#9ca3af' : '#f59e0b');
      b.style.cssText = 'position:absolute;width:22px;height:22px;border-radius:11px;font:600 11px/22px system-ui,sans-serif;text-align:center;cursor:pointer;padding:0;box-shadow:0 1px 3px rgba(0,0,0,.3);color:' + (p.pending ? '#4f46e5' : '#fff') + ';background:' + bg + ';border:' + (p.pending ? '2px dashed #4f46e5' : '2px solid #fff');
      b.style.left = (r.right + window.scrollX - 11) + 'px';
      b.style.top = (r.top + window.scrollY - 11) + 'px';
      b.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); post({ type: 'open', id: p.id }); });
      layer.appendChild(b);
    });
  }
  window.addEventListener('resize', drawPins);
  window.addEventListener('message', function (e) {
    if (e.source !== parent) return;
    var d = e.data || {};
    if (d.target !== 'docstride-mockup') return;
    if (d.type === 'pick') { picking = true; document.documentElement.style.cursor = 'crosshair'; }
    else if (d.type === 'cancel') stopPicking(false);
    else if (d.type === 'pins') { pins = Array.isArray(d.pins) ? d.pins : []; drawPins(); }
  });
  // Report the content's height so the frame can fit it (no blank gap, no cut-off). The body's own
  // box is measured, not the document's scrollHeight, which never drops below the frame's height.
  var lastHeight = 0;
  function reportSize() {
    var b = document.body; if (!b) return;
    var cs = getComputedStyle(b);
    var h = Math.ceil(b.getBoundingClientRect().bottom + window.scrollY + (parseFloat(cs.marginBottom) || 0));
    if (h > 0 && Math.abs(h - lastHeight) > 1) { lastHeight = h; post({ type: 'size', height: h }); }
  }
  function ready() {
    post({ type: 'ready' }); reportSize();
    if (typeof ResizeObserver !== 'undefined' && document.body) new ResizeObserver(function () { reportSize(); drawPins(); }).observe(document.body);
    setTimeout(reportSize, 300);
  }
  window.addEventListener('resize', reportSize);
  if (document.readyState === 'complete') ready(); else window.addEventListener('load', ready);
})();
`;

/** The mockup's HTML with the bridge script added (at the end of <body>, or appended). */
export function withAnnotationBridge(html: string): string {
  const tag = `<script data-docstride-bridge>${SCRIPT}</script>`;
  return /<\/body>/i.test(html) ? html.replace(/<\/body>(?![\s\S]*<\/body>)/i, `${tag}</body>`) : `${html}\n${tag}`;
}
