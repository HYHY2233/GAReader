'use strict';
(() => {
  const home = document.getElementById('library-home');
  const initial = JSON.parse(document.getElementById('paper-reaction-states').textContent);
  const reactions = window.GAReaderReactions;
  const panel = document.getElementById('paper-reaction-popover');
  const options = panel.querySelector('.paper-reaction-options');
  const exposed = 'inset(0% 0% 0% 0%)';
  let hovered = null;
  let active = null;
  let revealTimer;
  let showTimer;
  let hideTimer;
  let touch = null;
  let suppressTap = false;

  async function api(endpoint, method, data) {
    let response;
    try {
      response = await fetch(endpoint, {
        method,
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': home.dataset.csrf },
        body: JSON.stringify(data),
      });
    } catch {
      throw Error('无法连接网站，请恢复连接后重试。');
    }
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = Error(result.error || '反应未保存，请刷新页面后重试。');
      error.status = response.status;
      throw error;
    }
    return result;
  }

  function animatePanel(from, to, duration) {
    if (window.GAReaderReactionMotion.reduced()) return null;
    return panel.animate([{ clipPath: from === 'none' ? exposed : from }, { clipPath: to }], {
      duration, easing: 'cubic-bezier(.12,.7,.18,1)', fill: to === exposed ? 'backwards' : 'both',
    });
  }

  function closedClip() {
    return panel.dataset.direction === 'up' ? 'inset(100% 0% 0% 0%)' : 'inset(0% 0% 100% 0%)';
  }

  function closePanel(animated = false) {
    clearTimeout(hideTimer);
    const state = active;
    if (!state) return;
    if (animated && state.closing) return;
    const from = animated ? getComputedStyle(panel).clipPath : null;
    state.animation?.cancel();
    state.stopPreviews?.();
    state.stopPreviews = null;
    if (animated) {
      const shrink = animatePanel(from, closedClip(), 250);
      if (shrink) {
        state.closing = true;
        state.animation = shrink;
        panel.inert = true;
        shrink.finished.then(() => {
          if (active === state && state.animation === shrink) closePanel();
        }, () => {});
        return;
      }
    }
    delete state.controls.trigger.dataset.expanded;
    panel.hidden = true;
    panel.inert = false;
    active = null;
  }

  function dismiss() {
    clearTimeout(showTimer);
    closePanel();
  }

  function openPanel(controls) {
    const { trigger } = controls;
    if (!controls.canChoose() || !trigger.matches(':hover') || !trigger.isConnected) return;
    if (active?.controls === controls && active.closing) {
      const from = getComputedStyle(panel).clipPath;
      active.animation.cancel();
      active.animation = animatePanel(from, exposed, 300);
      active.closing = false;
      panel.inert = false;
      active.stopPreviews = reactions.animateOptions(options, panel);
      return;
    }
    closePanel();
    active = { controls };
    reactions.fillQuickPicker(options, controls.mine);
    const edge = 8;
    const rect = trigger.getBoundingClientRect();
    const above = rect.top - edge;
    const below = document.documentElement.clientHeight - rect.bottom - edge;
    const openUp = above >= 235 || above > below;
    const direction = openUp ? 'up' : 'down';
    panel.style.setProperty('--paper-reaction-space', `${(openUp ? above : below) + 1}px`);
    panel.style.width = `${rect.width}px`;
    panel.style.left = `${rect.left}px`;
    panel.dataset.direction = direction;
    panel.hidden = false;
    panel.scrollTop = 0;
    panel.style.top = `${openUp ? rect.top + 1 - panel.offsetHeight : rect.bottom - 1}px`;
    trigger.dataset.expanded = direction;
    active.animation = animatePanel(closedClip(), exposed, 300);
    active.stopPreviews = reactions.animateOptions(options, panel);
  }

  function scheduleClose() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => closePanel(true), 75);
  }

  function clearHover() {
    clearTimeout(revealTimer);
    if (hovered) delete hovered.trigger.dataset.reactionHover;
    hovered = null;
  }

  function endTouch() {
    if (touch) clearTimeout(touch.timer);
    touch = null;
  }

  function openTouchPicker() {
    if (!touch?.controls.canChoose()) return;
    suppressTap = true;
    touch.controls.openPicker();
  }

  for (const slot of home.querySelectorAll('[data-paper-reaction]')) {
    const id = slot.dataset.paperReaction;
    const controls = reactions.mountPaper(id, slot.dataset.reactionUrl, initial[id], api, window.notify);
    slot.append(controls.host);
    const { trigger } = controls;
    const card = slot.closest('[data-paper]');

    card.addEventListener('pointerenter', event => {
      if (event.pointerType !== 'mouse' || event.buttons) return;
      clearHover();
      hovered = controls;
      revealTimer = setTimeout(() => {
        if (controls.canChoose()) trigger.dataset.reactionHover = '';
      }, 300);
    });
    card.addEventListener('pointerleave', () => {
      if (hovered === controls) clearHover();
    });
    card.addEventListener('pointerdown', event => {
      if (event.pointerType !== 'touch' || !event.isPrimary ||
          event.target.closest('button,input,select,textarea,label,summary,a:not(.paper-title)')) return;
      endTouch();
      touch = { card, controls, id: event.pointerId, x: event.clientX, y: event.clientY,
        timer: setTimeout(openTouchPicker, 480) };
    });
    card.addEventListener('contextmenu', event => {
      if (touch?.card !== card) return;
      event.preventDefault();
      openTouchPicker();
    });

    trigger.addEventListener('pointerenter', event => {
      if (event.pointerType !== 'mouse' || event.buttons) return;
      if (active?.controls === controls) clearTimeout(hideTimer);
      clearTimeout(showTimer);
      if (active?.controls !== controls || active.closing) showTimer = setTimeout(() => openPanel(controls), 25);
    });
    trigger.addEventListener('pointerleave', event => {
      clearTimeout(showTimer);
      if (active?.controls === controls && !panel.contains(event.relatedTarget)) scheduleClose();
    });
    trigger.addEventListener('wheel', event => {
      if (active?.controls !== controls || active.closing || event.ctrlKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 36 : event.deltaMode === 2 ? panel.clientHeight : 1;
      panel.scrollTop += event.deltaY * unit;
    }, { passive: false });
  }

  panel.addEventListener('pointerenter', () => {
    clearTimeout(showTimer);
    clearTimeout(hideTimer);
  });
  panel.addEventListener('pointerleave', event => {
    if (active && !active.controls.trigger.contains(event.relatedTarget)) scheduleClose();
  });
  panel.addEventListener('click', event => {
    if (!active || active.closing) return;
    const reaction = event.target.closest('[data-reaction]');
    const search = event.target.closest('[data-paper-reaction-search]');
    if (!reaction && !search) return;
    const { controls } = active;
    if (reaction) {
      const origin = reactions.reactionOrigin(reaction);
      closePanel(true);
      controls.submit(reaction.dataset.reaction, origin);
    } else {
      dismiss();
      controls.openPicker();
    }
  });
  document.addEventListener('pointerdown', event => {
    suppressTap = false;
    if (!panel.contains(event.target)) dismiss();
  }, { capture: true });
  document.addEventListener('pointermove', event => {
    if (touch?.id === event.pointerId && Math.hypot(event.clientX - touch.x, event.clientY - touch.y) > 10) endTouch();
  }, { passive: true });
  for (const type of ['pointerup', 'pointercancel']) {
    document.addEventListener(type, event => { if (touch?.id === event.pointerId) endTouch(); });
  }
  document.addEventListener('click', event => {
    if (suppressTap && event.detail > 0) {
      event.preventDefault();
      event.stopPropagation();
      suppressTap = false;
    }
  }, { capture: true });
  document.addEventListener('focusin', event => {
    if (active && !panel.contains(event.target) && event.target !== active.controls.trigger) dismiss();
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    if (active) {
      event.preventDefault();
      if (panel.contains(document.activeElement)) {
        active.controls.trigger.focus({ preventScroll: true });
      }
    }
    dismiss();
  });
  document.addEventListener('scroll', event => {
    if (event.target !== panel) {
      endTouch();
      dismiss();
    }
  }, { capture: true, passive: true });
  window.addEventListener('resize', dismiss);
  window.addEventListener('blur', () => {
    endTouch();
    clearHover();
    dismiss();
  });
  window.addEventListener('gareader:preferences-changed', dismiss);
  matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', dismiss);
})();
