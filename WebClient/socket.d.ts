//
// Copyright © 2021-2027, David Priver <david@davidpriver.com>
//

declare const SOCKET: {
    readonly connected: boolean;
    on(event: any, cb: (...args: any[]) => void): void;
    emit(type: number, arg?: any, cb?: any): void;
    filterBuffered(pred: (msg: any[]) => boolean): void;
    emitBuffered(): void;
};
