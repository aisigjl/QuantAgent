() => {
    // Idempotent installation; events are delegated so Gradio can replace rows.
    if (window.__quantChatHistoryInstalled) return;
    window.__quantChatHistoryInstalled = true;
    const menu = document.createElement('div');
    menu.className = 'quant-chat-menu';
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', '对话操作');
    menu.hidden = true;
    const dialog = document.createElement('dialog');
    dialog.className = 'quant-chat-dialog';
    dialog.setAttribute('aria-labelledby', 'quant-chat-dialog-title');
    dialog.innerHTML = `<form><h3 id="quant-chat-dialog-title"></h3>
        <p class="quant-chat-target"></p><label for="quant-chat-name">对话名称</label>
        <input id="quant-chat-name" maxlength="80" autocomplete="off">
        <p class="quant-chat-error" role="alert"></p>
        <div class="quant-chat-dialog-actions"><button type="button" data-cancel>取消</button>
        <button type="submit" data-confirm></button></div></form>`;
    const toast = document.createElement('div');
    toast.className = 'quant-chat-toast';
    toast.setAttribute('role', 'status');
    toast.hidden = true;
    document.body.append(menu, dialog, toast);
    let target = null, action = '', returnFocus = null, busy = false, toastTimer;
    const name = dialog.querySelector('input');
    const error = dialog.querySelector('.quant-chat-error');
    const confirm = dialog.querySelector('[data-confirm]');
    const cancel = dialog.querySelector('[data-cancel]');

    function dismissMenu(restore = false) {
        menu.hidden = true;
        document.querySelectorAll('.chat-row-more').forEach(b => b.setAttribute('aria-expanded', 'false'));
        if (restore && returnFocus?.isConnected) returnFocus.focus();
    }
    function setBusy(value) {
        busy = value;
        confirm.disabled = cancel.disabled = name.disabled = value;
        confirm.textContent = value ? '正在保存…' : action === 'rename' ? '保存名称' : '删除对话';
    }
    function openDialog(kind) {
        action = kind;
        dismissMenu();
        const rename = kind === 'rename';
        dialog.querySelector('h3').textContent = rename ? '重命名对话' : '删除这条对话？';
        dialog.querySelector('.quant-chat-target').textContent = rename
            ? `为「${target.title}」设置一个便于查找的名称。`
            : `将删除「${target.title}」及其中的消息。其他对话不受影响，此操作无法撤销。`;
        dialog.querySelector('label').hidden = name.hidden = !rename;
        name.required = rename;
        name.value = target.title;
        error.textContent = '';
        confirm.classList.toggle('danger', !rename);
        setBusy(false);
        dialog.showModal();
        if (rename) { name.focus(); name.select(); } else cancel.focus();
    }
    for (const [kind, text] of [['rename', '重命名'], ['delete', '删除']]) {
        const button = document.createElement('button');
        button.type = 'button'; button.textContent = text;
        button.setAttribute('role', 'menuitem');
        if (kind === 'delete') button.className = 'danger';
        button.addEventListener('click', () => openDialog(kind));
        menu.append(button);
    }
    function openMenu(label, x, y, keyboard = false) {
        const radio = label.querySelector('input[type=radio]');
        if (!radio || radio.disabled || busy || dialog.open) return;
        target = {chat_id: radio.value, title: label.querySelector('span')?.textContent.split('\n')[0] || '新对话'};
        returnFocus = label.querySelector('.chat-row-more') || radio;
        dismissMenu();
        returnFocus.setAttribute('aria-expanded', 'true');
        menu.hidden = false;
        menu.style.left = `${Math.max(8, Math.min(x, innerWidth - menu.offsetWidth - 8))}px`;
        menu.style.top = `${Math.max(8, Math.min(y, innerHeight - menu.offsetHeight - 8))}px`;
        if (keyboard) menu.querySelector('button').focus();
    }
    document.addEventListener('contextmenu', e => {
        const label = e.target.closest('.chat-history-list label');
        if (!label) return;
        e.preventDefault();
        openMenu(label, e.clientX, e.clientY);
    });
    document.addEventListener('click', e => {
        const more = e.target.closest('.chat-row-more');
        if (!more) return;
        e.preventDefault(); e.stopPropagation();
        const rect = more.getBoundingClientRect();
        openMenu(more.closest('label'), rect.right, rect.bottom + 4, true);
    }, true);
    document.addEventListener('keydown', e => {
        const label = e.target.closest('.chat-history-list label');
        if (label && (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10'))) {
            e.preventDefault(); const rect = label.getBoundingClientRect();
            openMenu(label, rect.right - 30, rect.bottom, true);
        }
        if (menu.hidden) return;
        const buttons = [...menu.querySelectorAll('button')];
        if (e.key === 'Escape' || e.key === 'Tab') dismissMenu(e.key === 'Escape');
        if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) {
            e.preventDefault();
            const i = buttons.indexOf(document.activeElement);
            const next = e.key === 'Home' ? 0 : e.key === 'End' ? buttons.length - 1
                : (i + (e.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length;
            buttons[next].focus();
        }
    });
    document.addEventListener('pointerdown', e => {
        if (!menu.contains(e.target) && !e.target.closest('.chat-row-more')) dismissMenu();
    });
    document.addEventListener('scroll', () => dismissMenu(), true);
    window.addEventListener('resize', () => dismissMenu());
    cancel.addEventListener('click', () => dialog.close());
    dialog.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
    dialog.addEventListener('close', () => { if (returnFocus?.isConnected) returnFocus.focus(); });
    dialog.querySelector('form').addEventListener('submit', e => {
        e.preventDefault();
        if (busy) return;
        if (action === 'rename' && !name.value.trim()) {
            error.textContent = '请输入对话名称。'; name.focus(); return;
        }
        const bridge = document.querySelector('#chat-history-action textarea');
        if (!bridge) { error.textContent = '页面尚未就绪，请刷新后重试。'; return; }
        setBusy(true);
        const value = JSON.stringify({...target, action, title: name.value.trim(), nonce: Date.now()});
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(bridge, value);
        bridge.dispatchEvent(new Event('input', {bubbles: true}));
    });
    window.addEventListener('quant-chat-result', e => {
        setBusy(false);
        if (!e.detail.ok) { error.textContent = e.detail.message; return; }
        dialog.close();
        toast.textContent = e.detail.message; toast.hidden = false;
        clearTimeout(toastTimer); toastTimer = setTimeout(() => { toast.hidden = true; }, 2500);
    });
    function decorate() {
        document.querySelectorAll('.chat-history-list label').forEach(label => {
            const radio = label.querySelector('input[type=radio]');
            if (!radio) return;
            let button = label.querySelector('.chat-row-more');
            if (!button) {
                button = document.createElement('button');
                button.type = 'button'; button.className = 'chat-row-more'; button.textContent = '…';
                button.setAttribute('aria-haspopup', 'menu'); button.setAttribute('aria-expanded', 'false');
                label.append(button);
            }
            if (button.disabled !== radio.disabled) button.disabled = radio.disabled;
            const title = label.querySelector('span')?.textContent.split('\n')[0] || '新对话';
            const aria = `更多操作：${title}`;
            if (button.getAttribute('aria-label') !== aria) button.setAttribute('aria-label', aria);
        });
        if (document.querySelector('.chat-history-list input:disabled')) dismissMenu();
    }
    // Only observe list changes, not menu/dialog edits. Watch root until the tab mounts.
    const root = document.querySelector('.chat-workspace');
    if (root) {
        new MutationObserver(decorate).observe(root, {childList: true, subtree: true, attributes: true, attributeFilter: ['disabled']});
        decorate();
    }
}
