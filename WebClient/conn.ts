//
// Copyright © 2021-2027, David Priver <david@davidpriver.com>
//

type SocketListener = (arg?: any) => void;
type SocketFrame = [number] | [number, any];

const SOCKET = (function() {
    const proto = window.location.protocol === 'https:' ? 'wss://' : 'ws://';
    const url = proto + window.location.host + '/ws';
    const listeners = new Map<number | string, Array<SocketListener>>();
    let sendBuffer: Array<SocketFrame> = [];
    let ws: WebSocket | null = null;
    let connected = false;
    let reconnectTimer = 0;
    let reconnectDelay = 500;
    const MAX_DELAY = 5000;

    function dispatch(event: number | string, arg?: any): void {
        const cbs = listeners.get(event);
        if (!cbs) return;
        for (let i = 0; i < cbs.length; i++) {
            cbs[i](arg);
        }
    }

    function scheduleReconnect(): void {
        if (reconnectTimer) return;
        const jitter = Math.floor(Math.random() * 250);
        const delay = reconnectDelay + jitter;
        reconnectDelay = Math.min(reconnectDelay * 2, MAX_DELAY);
        reconnectTimer = window.setTimeout(function(): void {
            reconnectTimer = 0;
            connect();
        }, delay);
    }

    function connect(): void {
        if (ws && (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN)) {
            return;
        }
        const sock = new WebSocket(url);
        ws = sock;
        sock.onopen = function(): void {
            if (ws !== sock) return;
            connected = true;
            reconnectDelay = 500;
            dispatch('connect');
        };
        sock.onmessage = function(ev: MessageEvent): void {
            if (ws !== sock || typeof ev.data !== 'string') return;
            let msg: unknown;
            try {
                msg = JSON.parse(ev.data);
            } catch {
                return;
            }
            if (!Array.isArray(msg) || msg.length < 1) return;
            dispatch(msg[0], msg.length > 1 ? msg[1] : undefined);
        };
        sock.onclose = function(): void {
            if (ws !== sock) return;
            ws = null;
            connected = false;
            dispatch('disconnect');
            scheduleReconnect();
        };
        sock.onerror = function(): void {
            // onclose follows onerror
        };
    }

    window.addEventListener('online', function(): void {
        if (!connected) {
            if (reconnectTimer) {
                window.clearTimeout(reconnectTimer);
                reconnectTimer = 0;
            }
            reconnectDelay = 500;
            connect();
        }
    });

    connect();

    return {
        get connected(): boolean { return connected; },
        on(event: number | string, cb: SocketListener): void {
            let cbs = listeners.get(event);
            if (!cbs) {
                cbs = [];
                listeners.set(event, cbs);
            }
            cbs.push(cb);
        },
        emit(type: number, ...args: any[]): void {
            const frame: SocketFrame = args.length > 0 ? [type, args[0]] : [type];
            if (connected && ws && ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify(frame));
            } else {
                sendBuffer.push(frame);
            }
        },
        filterBuffered(pred: (msg: SocketFrame) => boolean): void {
            sendBuffer = sendBuffer.filter(pred);
        },
        emitBuffered(): void {
            if (!connected || !ws || ws.readyState !== WebSocket.OPEN) return;
            while (sendBuffer.length && connected && ws && ws.readyState === WebSocket.OPEN) {
                const frame = sendBuffer.shift()!;
                ws.send(JSON.stringify(frame));
            }
        },
    };
})();
