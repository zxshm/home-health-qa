'use strict';

// 页面标识只用于识别过期标签页。真正的会话凭据始终留在 HttpOnly Cookie 中。
const healthFetch = (() => {
    let view = document.querySelector('meta[name="health-view"]').content;
    const channel = 'BroadcastChannel' in window ? new BroadcastChannel('health-session') : null;
    const lifetime = 60 * 60 * 1000;
    let lastRequest = Date.now(), timer;
    function expire() {
        if (!view) return;
        view = '';
        clearTimeout(timer);
        channel?.close();
        if (document.body) document.body.replaceChildren();
        location.replace('/');
    }
    function schedule() {
        clearTimeout(timer);
        const remaining = lastRequest + lifetime - Date.now();
        if (remaining <= 0) expire();
        else timer = setTimeout(schedule, remaining);
    }
    if (channel) channel.onmessage = e => { if (e.data === view) expire(); };
    window.addEventListener('pageshow', e => { if (e.persisted) expire(); });
    document.addEventListener('visibilitychange', () => { if (!document.hidden) schedule(); });
    schedule();

    return async (path, options = {}) => {
        schedule();
        const sent = view;
        if (!sent) throw new Error('会话已过期');
        const headers = new Headers(options.headers);
        headers.set('X-Health-View', sent);
        const response = await fetch(path, {...options, headers});
        if (sent !== view) throw new Error('已忽略旧会话的结果');
        if (response.headers.get('X-Health-Stale')) {
            expire();
            throw new Error('会话已变更，请重新打开页面');
        }
        const next = response.headers.get('X-Health-View');
        if (next && next !== sent) {
            view = next;
            document.querySelector('meta[name="health-view"]').content = next;
            const formView = document.querySelector('#draft input[name=view]');
            if (formView) formView.value = next;
            channel?.postMessage(sent);
        }
        lastRequest = Date.now();
        schedule();
        return response;
    };
})();
