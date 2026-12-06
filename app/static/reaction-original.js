'use strict';
(() => {
  const { assetBase, playerSrc } = document.currentScript.dataset;
  const assets = new URL(assetBase, location.href);
  const motionPreference = matchMedia('(prefers-reduced-motion: reduce)');
  const files = {
    activate: ['effect-animation.tgs', 'activate-animation.tgs'],
    button: ['around-animation.tgs', 'center-icon.tgs'],
  };
  const cache = new Map();
  let playerReady;
  let active = null;

  function reduced() {
    return motionPreference.matches || document.documentElement.classList.contains('reduce-motion');
  }

  function canPlay(button) {
    if (reduced() || document.hidden || !button.isConnected || button.disabled || button.getAttribute('aria-pressed') !== 'true') return false;
    if (button.closest('[hidden],[inert],dialog:not([open]),details:not([open])')) return false;
    return button.getClientRects().length > 0;
  }

  function visible(button) {
    if (!canPlay(button)) return false;
    const rect = button.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.bottom > 0 && rect.top < innerHeight && rect.left < innerWidth;
  }

  function loadPlayer() {
    playerReady ??= new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = playerSrc;
      script.addEventListener('load', () => window.lottie ? resolve(window.lottie) : reject(Error('Player unavailable')), { once: true });
      script.addEventListener('error', () => { script.remove(); reject(Error('Player unavailable')); }, { once: true });
      document.head.append(script);
    }).catch(error => {
      playerReady = null;
      throw error;
    });
    return playerReady;
  }

  function loadAsset(path, image = false) {
    const url = new URL(path, assets).href;
    if (cache.has(url)) return cache.get(url);
    const promise = fetch(url).then(response => {
      if (!response.ok) throw Error('Motion asset unavailable');
      if (image) return response.blob();
      return new Response(response.body.pipeThrough(new DecompressionStream('gzip'))).text();
    }).catch(error => {
      cache.delete(url);
      throw error;
    });
    cache.set(url, promise);
    if (cache.size > 24) cache.delete(cache.keys().next().value);
    return promise;
  }

  function stop() {
    if (!active) return;
    const playback = active;
    active = null;
    clearTimeout(playback.timeout);
    if (playback.scrollFrame) cancelAnimationFrame(playback.scrollFrame);
    playback.shrink?.cancel();
    playback.flight?.cancel();
    removeFlight(playback);
    playback.observer.disconnect();
    playback.players.forEach(player => player.destroy());
    playback.element?.remove();
    if (playback.imageUrl) URL.revokeObjectURL(playback.imageUrl);
  }

  function position(playback) {
    const rect = playback.anchor.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    playback.element?.style.setProperty('--reaction-x', `${x + playback.offsetX}px`);
    playback.element?.style.setProperty('--reaction-y', `${y + playback.offsetY}px`);
    playback.flightElement?.style.setProperty('--reaction-x', `${x}px`);
    playback.flightElement?.style.setProperty('--reaction-y', `${y}px`);
  }

  function followScroll() {
    const playback = active;
    if (!playback || !(playback.element || playback.flightElement) || playback.scrollFrame) return;
    playback.scrollFrame = requestAnimationFrame(() => {
      playback.scrollFrame = 0;
      if (playback === active) position(playback);
    });
  }

  function place(playback, mode) {
    const { button, initialRect } = playback;
    const size = Math.min(mode === 'button' ? 122 : 238, innerWidth - 12, innerHeight - 12);
    const half = size / 2;
    const x = initialRect.left + initialRect.width / 2;
    const y = initialRect.top + initialRect.height / 2;
    const element = document.createElement('div');
    element.className = 'reaction-animation';
    element.dataset.mode = mode;
    element.setAttribute('aria-hidden', 'true');
    playback.element = element;
    playback.offsetX = Math.max(half, Math.min(innerWidth - half, x)) - x;
    playback.offsetY = Math.max(half, Math.min(innerHeight - half, y)) - y;
    position(playback);
    element.style.setProperty('--reaction-size', `${size}px`);
    (button.closest('dialog[open]') || document.body).append(element);
    if (typeof element.showPopover === 'function') {
      element.setAttribute('popover', 'manual');
      element.showPopover();
    }
  }

  function ready(player) {
    return new Promise((resolve, reject) => {
      player.addEventListener('DOMLoaded', resolve);
      player.addEventListener('destroy', resolve);
      player.addEventListener('data_failed', () => reject(Error('Motion asset could not be rendered')));
      if (player.isLoaded) resolve();
    });
  }

  function preview(icon, item, phase) {
    if (!icon || !item?.motion || reduced() || document.hidden || !('DecompressionStream' in window)) return;
    const layer = document.createElement('span');
    layer.className = 'reaction-option-motion';
    let cancelled = false;
    let player;
    const cancel = () => {
      if (cancelled) return;
      cancelled = true;
      player?.destroy();
      layer.remove();
    };
    Promise.all([loadPlayer(), loadAsset(`${item.motion}/${phase}-animation.tgs`)]).then(async ([lottie, data]) => {
      if (cancelled || !icon.isConnected || reduced() || document.hidden) return;
      icon.append(layer);
      player = lottie.loadAnimation({ container: layer, renderer: 'svg', animationData: JSON.parse(data), loop: false, autoplay: false });
      await ready(player);
      if (cancelled) return;
      layer.classList.add('is-playing');
      player.addEventListener('complete', cancel);
      player.goToAndPlay(0, true);
    }).catch(cancel);
    return cancel;
  }

  function removeFlight(playback) {
    if (!playback.flightElement) return;
    playback.flightElement.remove();
    playback.flightElement = null;
    delete playback.button.dataset.reactionFlying;
  }

  function fly(playback, origin) {
    const target = playback.anchor.getBoundingClientRect();
    const dx = origin.rect.left + origin.rect.width / 2 - target.left - target.width / 2;
    const dy = origin.rect.top + origin.rect.height / 2 - target.top - target.height / 2;
    const arc = Math.min(48, 12 + Math.hypot(dx, dy) * .2);
    const scale = origin.rect.width / target.width;
    const image = document.createElement('img');
    image.className = 'reaction-flight';
    image.alt = '';
    image.src = origin.src;
    image.style.width = `${target.width}px`;
    playback.flightElement = image;
    playback.button.dataset.reactionFlying = '';
    position(playback);
    document.body.append(image);
    playback.flight = image.animate([
      { transform: `translate(${dx}px, ${dy}px) scale(${scale})` },
      { transform: `translate(${dx * .5}px, ${dy * .5 - arc}px) scale(${Math.max(1, scale) * 1.12})`, offset: .5 },
      { transform: 'none' },
    ], { duration: 300, easing: 'ease-out', fill: 'forwards' });
    return playback.flight.finished.then(() => removeFlight(playback), () => removeFlight(playback));
  }

  function shrinkToButton(element, button, durationMs) {
    const icon = (button.querySelector('.reaction-icon') || button).getBoundingClientRect();
    const main = element.querySelector('.reaction-animation-main').getBoundingClientRect();
    const scale = Math.min(1, icon.width / main.width);
    const x = icon.left + icon.width / 2 - (main.left + main.width / 2);
    const y = icon.top + icon.height / 2 - (main.top + main.height / 2);
    const duration = Math.min(durationMs, 1000);
    return element.animate([
      { transform: 'none' },
      { transform: `translate(${x}px, ${y}px) scale(${scale})` },
    ], { delay: durationMs - duration, duration, easing: 'ease-in-out', fill: 'forwards' });
  }

  async function play(button, item, mode, origin = null) {
    if (!visible(button) || !('DecompressionStream' in window)) return;
    stop();
    const observer = new MutationObserver(() => {
      if (!canPlay(button)) stop();
    });
    for (let element = button; element; element = element.parentElement) {
      observer.observe(element, { childList: true, attributes: true, attributeFilter: ['class', 'aria-pressed', 'disabled', 'hidden', 'open', 'inert'] });
    }
    const anchor = button.querySelector('.reaction-icon') || button;
    const playback = { button, anchor, initialRect: anchor.getBoundingClientRect(), players: [], observer, timeout: setTimeout(stop, 5500) };
    active = playback;
    try {
      const flight = origin && fly(playback, origin);
      if (!item.motion) {
        await flight;
        if (active === playback) stop();
        return;
      }
      const renderedCenter = mode === 'button' ? item.button_icon : null;
      const [background, icon] = files[mode];
      const [lottie, , ...layers] = await Promise.all([
        loadPlayer(), flight, loadAsset(`${item.motion}/${background}`),
        renderedCenter ? loadAsset(renderedCenter.path, true) : loadAsset(`${item.motion}/${icon}`),
      ]);
      if (playback !== active) return;
      if (!canPlay(button)) { stop(); return; }
      place(playback, mode);
      let image;
      layers.forEach((data, index) => {
        const container = document.createElement('span');
        if (index === 1) container.className = 'reaction-animation-main';
        playback.element.append(container);
        if (typeof data === 'string') {
          playback.players.push(lottie.loadAnimation({ container, renderer: 'svg', animationData: JSON.parse(data), loop: false, autoplay: false }));
        } else {
          image = document.createElement('img');
          image.alt = '';
          playback.imageUrl = URL.createObjectURL(data);
          container.append(image);
        }
      });
      await Promise.all(playback.players.map(ready));
      if (playback !== active) return;
      if (!canPlay(button)) { stop(); return; }
      clearTimeout(playback.timeout);
      const durationMs = 1000 * Math.max(renderedCenter?.duration ?? 0, ...playback.players.map(player => player.getDuration()));
      if (mode === 'activate') playback.shrink = shrinkToButton(playback.element, button, durationMs);
      playback.timeout = setTimeout(stop, durationMs + 100);
      if (image) image.src = playback.imageUrl;
      playback.players.forEach(player => player.goToAndPlay(0, true));
    } catch {
      if (playback === active) stop();
    }
  }

  window.addEventListener('pagehide', stop);
  window.addEventListener('resize', stop);
  document.addEventListener('scroll', followScroll, { capture: true, passive: true });
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
  motionPreference.addEventListener('change', () => { if (reduced()) stop(); });
  window.addEventListener('gareader:preferences-changed', () => { if (reduced()) stop(); });
  window.GAReaderReactionMotion = { play, preview, reduced };
})();
