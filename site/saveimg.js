// Saving PNGs. On phones (iPhone especially) a download link only lands in Files, so where the
// browser can share files we open the share sheet instead, which has "Save Image" (Photos).
// Share must start from a tap; rendering can take longer than the browser allows, so if the
// first attempt is refused the button turns into "Tap to save" and the next tap shares at once.
(function () {
  const touch = matchMedia('(pointer: coarse)').matches || /iPhone|iPad|iPod|Android/i.test(navigator.userAgent);
  const canShareFile = f => { try { return !!(navigator.canShare && navigator.canShare({files: [f]})); } catch (e) { return false; } };
  function download(blob, name) {
    const url = URL.createObjectURL(blob), a = document.createElement('a');
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }
  async function toBlob(src) { return src instanceof Blob ? src : (await fetch(src)).blob(); }
  window.savePng = async function (src, name, btn) {
    name = name.replace(/[^A-Za-z0-9 ._-]/g, ' ').replace(/\s+/g, ' ').trim();
    if (!/\.png$/i.test(name)) name += '.png';
    const blob = await toBlob(src);
    const file = new File([blob], name, {type: 'image/png'});
    if (!touch || !canShareFile(file)) { download(blob, name); return 'saved'; }
    try { await navigator.share({files: [file]}); return 'shared'; }
    catch (e) {
      if (e && e.name === 'AbortError') return 'cancelled';
      if (btn) { btn._pending = file; btn._label = btn._label || btn.textContent; btn.textContent = 'Tap to save'; return 'pending'; }
      download(blob, name); return 'saved';
    }
  };
  // Call first thing in a click handler: if this button has an image waiting, share it now.
  window.sharePending = function (btn) {
    const f = btn && btn._pending; if (!f) return false;
    btn._pending = null; btn.textContent = btn._label || 'Download PNG';
    navigator.share({files: [f]}).catch(e => { if (!e || e.name !== 'AbortError') download(f, f.name); });
    return true;
  };
})();
