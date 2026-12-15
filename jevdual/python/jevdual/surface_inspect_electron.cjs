// Optional Electron main-process adapter. The application explicitly serves one
// already-loaded, trusted window until navigation or close. No debugger is used.
"use strict";
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const collect = fs.readFileSync(path.join(__dirname, "surface_inspect_dom.js"), "utf8");

function serveSurface({window, nativeWindowId, expectedURL, socketPath}) {
    const dir = fs.statSync(path.dirname(socketPath));
    if (!path.isAbsolute(socketPath) || !dir.isDirectory() || dir.uid !== process.getuid() ||
        (dir.mode & 0o077) || fs.existsSync(socketPath)) throw Error("Need a fresh private socket path");
    const url = new URL(expectedURL);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password ||
        url.href !== expectedURL) throw Error("Need an exact trusted renderer URL");
    const contents = window.webContents, frame = contents.mainFrame, windowId = nativeWindowId(window);
    const rendererId = contents.id;
    let retired = false, reading = false;
    const live = () => !retired && !window.isDestroyed() && window.isVisible() &&
        !contents.isDestroyed() && !contents.isLoadingMainFrame() && contents.mainFrame === frame &&
        window.webContents === contents && contents.getURL() === expectedURL &&
        contents.id === rendererId && nativeWindowId(window) === windowId;
    if (!Number.isSafeInteger(windowId) || windowId <= 0 || !live()) throw Error("Window is unavailable");

    // Only application configuration enters the fixed source, never socket data.
    const code = "(" + collect + ")(" + JSON.stringify(expectedURL) + ")";
    const server = net.createServer(socket => {
        socket.setTimeout(3000, () => socket.destroy());
        socket.on("error", () => socket.destroy());
        socket.write(JSON.stringify({schema: "footwork.renderer.ready/1",
            window_id: windowId, renderer_id: rendererId}) + "\n");
        let buffer = "";
        const receive = async data => {
            buffer += data.toString("utf8");
            if (buffer.length > 512) return socket.destroy();
            if (!buffer.includes("\n")) return;
            socket.off("data", receive);
            let request;
            try { request = JSON.parse(buffer); } catch { return socket.destroy(); }
            if (!request || Object.keys(request).sort().join(",") !== "nonce,renderer_id,schema,window_id" ||
                request.schema !== "footwork.renderer.observe/1" || typeof request.nonce !== "string" ||
                !/^[0-9a-f]{32}$/.test(request.nonce) || request.window_id !== windowId ||
                request.renderer_id !== rendererId || reading) return socket.destroy();
            reading = true;
            try {
                if (!live()) return socket.destroy();
                const tree = await contents.executeJavaScriptInIsolatedWorld(17423, [{code}], false);
                if (!tree || !live() || socket.destroyed) return socket.destroy();
                const line = JSON.stringify({...request, tree}) + "\n";
                if (Buffer.byteLength(line) > 65536) return socket.destroy();
                socket.end(line);
            } catch {
                socket.destroy();
            } finally {
                reading = false;
            }
        };
        socket.on("data", receive);
    });
    server.maxConnections = 1;
    function retire() {
        retired = true;
        if (server.listening) server.close();
        contents.off("did-start-navigation", retire);
        contents.off("destroyed", retire);
    }
    contents.once("did-start-navigation", retire);
    contents.once("destroyed", retire);
    server.once("close", retire);
    server.once("error", retire);
    server.listen(socketPath, () => {
        if (retired) return server.close();
        fs.chmodSync(socketPath, 0o600);
    });
    return server;
}

module.exports = {serveSurface};
