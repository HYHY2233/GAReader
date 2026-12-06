'use strict';
(() => {
  const reactions = window.GAReaderReactions;
  const menu = document.getElementById('comment-context-menu');
  const quick = menu.querySelector('.comment-menu-quick');
  const more = menu.querySelector('.comment-menu-more');
  const full = menu.querySelector('#comment-menu-full');
  const search = full.querySelector('input');
  const grid = full.querySelector('.comment-menu-grid');
  const empty = full.querySelector('[data-comment-reaction-empty]');
  const operations = menu.querySelector('.comment-menu-actions');
  const comments = new WeakMap();
  const nativeControls = 'a,button,input,textarea,select,summary,[contenteditable]';
  let active = null;
  let press = null;
  let suppressTap = false;

  function position() {
    if (!active) return;
    const edge = 8;
    const { x, y } = active;
    const { clientWidth, clientHeight } = document.documentElement;
    const width = menu.offsetWidth;
    const height = menu.offsetHeight;
    const top = y + height <= clientHeight - edge ? y : y - height;
    menu.style.left = `${Math.max(edge, Math.min(x, clientWidth - width - edge))}px`;
    menu.style.top = `${Math.max(edge, Math.min(top, clientHeight - height - edge))}px`;
  }

  function close(restoreFocus = false) {
    const current = active;
    if (!current) return;
    active = null;
    current.stopQuick?.();
    current.stopGrid?.();
    menu.hidePopover?.();
    menu.hidden = true;
    current.controls.trigger.setAttribute('aria-expanded', 'false');
    if (restoreFocus) current.controls.trigger.focus({ preventScroll: true });
  }

  function showGrid() {
    if (!active) return;
    active.stopGrid?.();
    empty.hidden = reactions.fillContextOptions(grid, active.controls.mine, search.value) !== 0;
    grid.scrollTop = 0;
    active.stopGrid = reactions.animateOptions(grid, grid);
    position();
  }

  function setExpanded(expanded) {
    more.setAttribute('aria-expanded', String(expanded));
    more.setAttribute('aria-label', expanded ? '收起表情' : '展开全部表情');
    full.hidden = !expanded;
    operations.hidden = expanded;
    if (expanded) {
      showGrid();
      if (more.matches(':focus-visible')) search.focus({ preventScroll: true });
    } else {
      active?.stopGrid?.();
      search.value = '';
      position();
    }
  }

  function showOperations(comment) {
    operations.replaceChildren();
    function add(label, invoke, disabled = false) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.disabled = disabled;
      button.addEventListener('click', () => {
        close(true);
        invoke();
      });
      operations.append(button);
    }
    for (const button of comment.actions.querySelectorAll(':scope > button:not(.comment-menu-trigger)')) {
      add(button.textContent, () => {
        if (button.isConnected && !button.disabled) button.click();
      }, button.disabled);
    }
    if (navigator.clipboard?.writeText) {
      add('复制文字', async () => {
        try {
          await navigator.clipboard.writeText(comment.body.textContent);
          comment.announce('已复制文字');
        } catch {
          comment.announce('复制失败，可以选中文字后复制。');
        }
      });
    }
  }

  function open(comment, x, y) {
    if (!visible(comment) || !comment.controls.canChoose() || document.querySelector('dialog[open]')) return false;
    close();
    active = { ...comment, x, y };
    reactions.fillContextOptions(quick, comment.controls.mine);
    showOperations(comment);
    setExpanded(false);
    menu.hidden = false;
    menu.showPopover?.();
    position();
    comment.controls.trigger.setAttribute('aria-expanded', 'true');
    active.stopQuick = reactions.animateOptions(quick, menu);
    menu.focus({ preventScroll: true });
    return true;
  }

  function openAtTrigger(comment) {
    const rect = comment.controls.trigger.getBoundingClientRect();
    open(comment, rect.left, rect.bottom + 4);
  }

  function selectedTextIn(body) {
    const selection = getSelection();
    return selection?.rangeCount && !selection.isCollapsed && selection.getRangeAt(0).intersectsNode(body);
  }

  function lookup(event) {
    const block = event.target.closest?.('.comment, .annotation-card, .annotation-reply');
    return comments.get(block?.querySelector(':scope > [data-comment-menu-body]'));
  }

  function visible(comment) {
    return comment?.body.isConnected && comment.body.getClientRects().length && !comment.controls.trigger.disabled;
  }

  function outside(target) {
    return !menu.contains(target) && !active?.controls.trigger.contains(target);
  }

  function cancelPress() {
    if (press) clearTimeout(press.timer);
    press = null;
  }

  function openFromPress() {
    if (!press) return false;
    if (press.opened) return true;
    press.opened = open(press.comment, press.x, press.y);
    if (press.opened) suppressTap = true;
    return press.opened;
  }

  function bind(body, controls, actions, announce) {
    const comment = { body, controls, actions, announce };
    body.dataset.commentMenuBody = '';
    comments.set(body, comment);
    actions.append(controls.trigger);
    controls.trigger.addEventListener('click', () => {
      if (active?.body === body) close(true);
      else openAtTrigger(comment);
    });
  }

  document.addEventListener('contextmenu', event => {
    if (event.defaultPrevented) return;
    const comment = lookup(event);
    if (!comment) return;
    if (press?.comment === comment) {
      if (openFromPress()) event.preventDefault();
      return;
    }
    if (event.target !== comment.controls.trigger &&
        (event.target.closest(nativeControls) || selectedTextIn(comment.body))) return;
    const trigger = comment.controls.trigger.getBoundingClientRect();
    const x = event.clientX || event.clientY ? event.clientX : trigger.left;
    const y = event.clientX || event.clientY ? event.clientY : trigger.bottom;
    if (open(comment, x, y)) event.preventDefault();
  });
  document.addEventListener('pointerdown', event => {
    if (event.pointerType !== 'touch' || !event.isPrimary || event.target.closest?.(nativeControls)) return;
    const comment = lookup(event);
    if (!comment?.controls.canChoose()) return;
    press = { comment, id: event.pointerId, x: event.clientX, y: event.clientY, timer: setTimeout(openFromPress, 480) };
  });
  document.addEventListener('pointerdown', event => {
    suppressTap = false;
    cancelPress();
    if (outside(event.target)) close();
  }, { capture: true });
  document.addEventListener('pointermove', event => {
    if (press?.id === event.pointerId && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 10) cancelPress();
  }, { passive: true });
  for (const type of ['pointerup', 'pointercancel']) {
    document.addEventListener(type, event => { if (press?.id === event.pointerId) cancelPress(); });
  }
  document.addEventListener('click', event => {
    if (!suppressTap || event.detail === 0) return;
    suppressTap = false;
    event.preventDefault();
    event.stopPropagation();
    if (active) menu.focus({ preventScroll: true });
  }, { capture: true });

  more.addEventListener('click', () => setExpanded(full.hidden));
  search.addEventListener('input', showGrid);
  menu.addEventListener('click', event => {
    const button = event.target.closest('button[data-reaction]');
    if (!active || !button) return;
    const { controls } = active;
    const origin = reactions.reactionOrigin(button);
    close(true);
    if (controls.canChoose()) controls.submit(button.dataset.reaction, origin);
  });
  document.addEventListener('keydown', event => {
    suppressTap = false;
    if (active && event.key === 'Escape' && !event.isComposing) {
      event.preventDefault();
      close(true);
    }
  });
  document.addEventListener('focusin', event => {
    // A long-press release can focus the annotation card before the synthetic click.
    if (!suppressTap && outside(event.target)) close();
  });
  document.addEventListener('scroll', event => {
    if (menu.contains(event.target)) return;
    cancelPress();
    close();
  }, { capture: true, passive: true });
  const changes = new MutationObserver(() => {
    if (active && !visible(active)) close();
    if (press && !visible(press.comment)) cancelPress();
  });
  for (const surface of document.querySelectorAll('#comment-list, #annotation-rail, #annotation-inline, #annotation-overview')) {
    changes.observe(surface, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden', 'open', 'disabled'] });
  }
  window.addEventListener('resize', position);
  window.addEventListener('blur', () => { cancelPress(); close(); });

  window.GAReaderCommentMenu = { bind };
})();
