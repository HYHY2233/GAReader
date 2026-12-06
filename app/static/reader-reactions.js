'use strict';
(() => {
  const { items, quick } = JSON.parse(document.getElementById('reader-reaction-catalog').textContent);
  const entries = new Map(items.map(item => [item.emoji, item]));
  const assets = new URL(document.currentScript.dataset.assetBase, location.href);
  const picker = document.getElementById('reaction-picker');
  const search = picker.querySelector('input');
  const grid = picker.querySelector('.reaction-picker-grid');
  const empty = picker.querySelector('[data-reaction-empty]');
  const widgets = new Map();
  const latest = new Map();
  const inFlight = new Set();
  const requests = new WeakSet();
  let issued = 0;
  let pickerAction = null;

  // An unavailable observation fences off every request already in flight.
  function beginRequest() {
    const request = Object.freeze({ sequence: ++issued });
    requests.add(request);
    return request;
  }

  function update(id, state, available = true, request) {
    const old = latest.get(id);
    const sequence = requests.has(request) ? request.sequence : 0;
    const barrier = old?.barrier ?? -1;
    if (barrier >= 0 && sequence <= barrier) return false;
    const countVersion = old?.countVersion ?? -1;
    if (available && countVersion >= 0 && (!Number.isInteger(state.version) || state.version < countVersion)) return false;
    latest.set(id, {
      state, available, barrier: available ? barrier : issued,
      countVersion: Math.max(countVersion, Number.isInteger(state.version) ? state.version : -1),
    });
    for (const item of widgets.get(id) || []) {
      if (item.host.isConnected) item.paint(state, available);
    }
    return true;
  }

  function renderIcon(emoji) {
    const node = document.createElement('span');
    node.className = 'reaction-icon';
    node.setAttribute('aria-hidden', 'true');
    const item = entries.get(emoji);
    const fallback = emoji === 'tieba-huaji' ? '滑稽' : emoji;
    if (!item) {
      node.textContent = fallback;
      return node;
    }
    const image = document.createElement('img');
    image.alt = '';
    image.loading = 'lazy';
    image.decoding = 'async';
    image.src = new URL(item.icon, assets);
    image.addEventListener('error', () => { node.textContent = fallback; }, { once: true });
    node.append(image);
    return node;
  }

  function normalize(value) {
    return value.normalize('NFKC').replace(/\uFE0F/g, '').toLocaleLowerCase().trim();
  }

  function renderOptions(container, options, mine) {
    const content = document.createDocumentFragment();
    for (const item of options) {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.reaction = item.emoji;
      button.title = item.label;
      button.setAttribute('aria-label', item.label);
      button.setAttribute('aria-pressed', String(mine === item.emoji));
      const label = document.createElement('span');
      label.textContent = item.label;
      button.append(renderIcon(item.emoji), label);
      content.append(button);
    }
    container.replaceChildren(content);
  }

  function filterOptions(options, value) {
    const query = normalize(value);
    return options.filter(item => normalize(`${item.emoji} ${item.label} ${item.keywords}`).includes(query));
  }

  function fillPicker(mine) {
    const options = filterOptions(items, search.value);
    renderOptions(grid, options, mine);
    grid.scrollTop = 0;
    empty.hidden = options.length > 0;
  }

  const defaultReaction = quick[0];
  const ordered = [...new Set([...quick, ...entries.keys()])].map(emoji => entries.get(emoji));

  function fillQuickPicker(container, mine) {
    renderOptions(container, ordered.slice(1), mine);
  }

  function fillContextOptions(container, mine, query) {
    const options = query === undefined ? ordered.slice(0, quick.length) : filterOptions(ordered, query);
    renderOptions(container, options, mine);
    return options.length;
  }

  function previewOption(button, phase) {
    const item = entries.get(button.dataset.reaction);
    return window.GAReaderReactionMotion?.preview(button.querySelector('.reaction-icon'), item, phase);
  }

  function reactionOrigin(button) {
    const icon = button.querySelector('.reaction-icon');
    const image = icon?.querySelector('img');
    if (!image || !icon.getClientRects().length) return null;
    return { rect: icon.getBoundingClientRect(), src: image.currentSrc || image.src };
  }

  function animateOptions(container, root) {
    if (window.GAReaderReactionMotion.reduced()) return () => {};
    const previews = new Map();
    const appeared = new WeakSet();

    function stopPreview(button) {
      previews.get(button)?.();
      previews.delete(button);
    }

    function startPreview(button, phase, delay = 0) {
      stopPreview(button);
      let cancel;
      const timer = setTimeout(() => { cancel = previewOption(button, phase); }, delay);
      previews.set(button, () => { clearTimeout(timer); cancel?.(); });
    }

    const observer = new IntersectionObserver(changes => {
      let order = 0;
      for (const { target, isIntersecting, intersectionRatio } of changes) {
        if (!isIntersecting || intersectionRatio < .5) stopPreview(target);
        else if (!appeared.has(target) && !target.matches(':hover')) {
          appeared.add(target);
          startPreview(target, 'appear', 35 * order++);
        }
      }
    }, { root, threshold: .5 });
    for (const button of container.children) observer.observe(button);

    function enter(event) {
      const button = event.target.closest('button[data-reaction]');
      if (button && !button.contains(event.relatedTarget)) startPreview(button, 'select');
    }

    function leave(event) {
      const button = event.target.closest('button[data-reaction]');
      if (button && !button.contains(event.relatedTarget)) stopPreview(button);
    }

    container.addEventListener('pointerover', enter);
    container.addEventListener('pointerout', leave);
    return () => {
      observer.disconnect();
      container.removeEventListener('pointerover', enter);
      container.removeEventListener('pointerout', leave);
      previews.forEach(cancel => cancel());
      previews.clear();
    };
  }

  search.addEventListener('input', () => fillPicker(pickerAction?.mine));
  grid.addEventListener('click', event => {
    const button = event.target.closest('button[data-reaction]');
    if (!button || !pickerAction) return;
    const action = pickerAction;
    const origin = action.paper ? reactionOrigin(button) : null;
    picker.close();
    action.submit(button.dataset.reaction, origin);
  });
  picker.addEventListener('close', () => {
    if (!picker.open) pickerAction = null;
  });
  picker.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.isComposing) {
      event.preventDefault();
      picker.close();
    }
  });

  function mountReaction({ id, endpoint, reaction, paper = false, deleted = false }, api, status) {
    const host = document.createElement('div');
    host.className = 'reaction-bar';
    host.classList.add(paper ? 'paper-reaction-bar' : 'comment-reaction-bar');
    host.setAttribute('role', 'group');
    host.setAttribute('aria-label', paper ? '文章表情反应，每人可选一项' : '表情反应，每人可选一项');
    if (deleted) return { host };

    let state = reaction || { counts: {}, mine: null };
    let available = true;
    const buttons = new Map();
    const more = document.createElement('button');
    more.type = 'button';
    more.setAttribute('aria-haspopup', 'dialog');
    if (paper) {
      more.className = 'reaction-more';
      more.setAttribute('aria-controls', picker.id);
      more.setAttribute('aria-label', '添加表情');
      more.replaceChildren(renderIcon(defaultReaction));
      host.append(more);
    } else {
      more.className = 'comment-menu-trigger';
      more.dataset.action = `comment-menu-${id}`;
      more.textContent = '⋯';
      more.setAttribute('aria-label', '评论操作与表情');
      more.setAttribute('aria-controls', 'comment-context-menu');
      more.setAttribute('aria-expanded', 'false');
    }

    async function submit(emoji, origin = null) {
      const current = latest.get(id);
      if (inFlight.has(id) || current?.available === false) return;
      if (!(widgets.get(id) || []).some(widget => widget.host.isConnected)) {
        status('内容已更新，请重新选择表情。');
        return;
      }
      inFlight.add(id);
      for (const widget of widgets.get(id) || []) widget.host.setAttribute('aria-busy', 'true');
      const request = beginRequest();
      const before = current?.state || state;
      const undo = before.mine === emoji;
      const mode = before.counts[emoji] > 0 ? 'button' : 'activate';
      try {
        const result = await api(endpoint, undo ? 'DELETE' : 'PUT', undo ? {} : { emoji });
        const accepted = update(id, result, true, request);
        status(accepted ? (undo ? '已撤回反应' : '已保存反应') : '讨论状态已更新；反应按最新可见状态显示。');
        const button = host.isConnected ? buttons.get(emoji)?.element :
          (widgets.get(id) || []).find(widget => widget.host.isConnected)?.button(emoji);
        const item = entries.get(emoji);
        if (accepted && !undo && result.mine === emoji && button && item && (item.motion || origin)) {
          window.GAReaderReactionMotion?.play(button, item, mode, origin);
        }
      } catch (error) {
        if ([403, 404].includes(error.status)) update(id, { counts: {}, mine: null, version: null }, false, request);
        status(error.message || '反应未确认保存，请重试。', true);
      } finally {
        inFlight.delete(id);
        for (const widget of widgets.get(id) || []) widget.host.removeAttribute('aria-busy');
      }
    }

    function createButton(emoji) {
      const element = document.createElement('button');
      const count = document.createElement('span');
      const label = entries.get(emoji)?.label ?? (emoji === '💡' ? '有启发' : emoji);
      element.type = 'button';
      element.title = label;
      element.dataset.action = `${paper ? 'paper-reaction' : 'reaction'}-${id}-${emoji}`;
      element.append(renderIcon(emoji), ' ', count);
      element.addEventListener('click', () => submit(emoji));
      const row = { element, count, label };
      buttons.set(emoji, row);
      return row;
    }

    function paint(next, nextAvailable = true) {
      if (nextAvailable && Number.isInteger(next.version) && Number.isInteger(state.version) && next.version < state.version) return;
      state = next;
      available = nextAvailable;
      const visible = new Set();
      Object.keys(state.counts).filter(emoji => state.counts[emoji] > 0).forEach(emoji => visible.add(emoji));
      for (const [emoji, row] of buttons) {
        if (!visible.has(emoji)) {
          if (available && row.element.matches(':focus-visible')) more.focus({ preventScroll: true });
          row.element.remove();
          buttons.delete(emoji);
        }
      }
      let cursor = host.firstChild;
      for (const emoji of visible) {
        const { element, count, label } = buttons.get(emoji) || createButton(emoji);
        if (element !== cursor) host.insertBefore(element, cursor);
        cursor = element.nextSibling;
        element.disabled = !available;
        const total = state.counts[emoji] || 0;
        count.textContent = String(total);
        element.setAttribute('aria-pressed', String(state.mine === emoji));
        element.setAttribute('aria-label', `${label}，${total} 人${state.mine === emoji ? '，点击撤回' : ''}`);
      }
      more.disabled = !available;
      if (!available && picker.open && pickerAction?.host === host) picker.close();
    }

    function canChoose() {
      return available && !picker.open && !inFlight.has(id);
    }

    function openPicker() {
      if (!canChoose()) return;
      pickerAction = { host, submit, paper, mine: state.mine };
      search.value = '';
      fillPicker(state.mine);
      picker.showModal();
    }

    if (paper) {
      more.addEventListener('click', event => {
        if (event.pointerType === 'mouse') submit(defaultReaction, reactionOrigin(more));
        else openPicker();
      });
    }
    widgets.set(id, (widgets.get(id) || []).filter(widget => widget.host.isConnected));
    widgets.get(id).push({ host, paint, button: emoji => buttons.get(emoji)?.element });
    update(id, state);
    const cached = latest.get(id);
    paint(cached.state, cached.available);
    return { host, trigger: more, submit, openPicker, canChoose, get mine() { return state.mine; } };
  }

  function mountComment(comment, api, status) {
    return mountReaction({ id: comment.id, endpoint: `comments/${comment.id}/reaction/`,
      reaction: comment.reaction, deleted: comment.body === null || comment.hidden }, api, status);
  }

  function mountPaper(id, endpoint, reaction, api, status) {
    return mountReaction({ id, endpoint, reaction, paper: true }, api, status);
  }

  function applyStates(items, request) {
    for (const item of items) update(item.id, item.reaction, item.available !== false, request);
  }

  function applyComments(items, request) {
    for (const item of items) {
      update(item.id, item.reaction || { counts: {}, mine: null }, item.body !== null, request);
      if (item.replies) applyComments(item.replies, request);
    }
  }

  window.GAReaderReactions = {
    mountComment, mountPaper, fillQuickPicker, fillContextOptions, animateOptions, reactionOrigin,
    beginRequest, applyStates, applyComments,
  };
})();
