// Both sources are local drawings. No tile service, location, camera, microphone or screen access.
export function mapView(root, {button, heading, send, $, all}) {
  root.innerHTML = heading("Waterfront", "City guide") + `<div class="map paper">
    <canvas width="960" height="500" aria-label="Harbor map" data-target="Harbor map"></canvas>
    ${["Museum", "Park", "Pier"].map(name => button(name, name, 'class="pin"')).join("")}
    <div class="controls">${button("Pan east", "East →")}${button("Zoom in", "+") }${button("Zoom out", "−")}</div>
    <strong role="status" data-result hidden></strong>
    <span class="scale"></span></div>`;
  const canvas = $("canvas", root), ctx = canvas.getContext("2d");
  const pins = all(".pin", root), card = $("[data-result]", root);
  let center = [0, 0], level = 1, start;
  function draw() {
    const scale = 1.5 ** (level - 1);
    ctx.setTransform(scale, 0, 0, scale, 480-center[0]*scale, 250-center[1]*scale);
    ctx.fillStyle = "#eee9d9";
    ctx.fillRect(-2000, -2000, 4000, 4000);
    ctx.fillStyle = "#b6d3ac";
    ctx.fillRect(-50, 30, 200, 140);
    ctx.fillRect(-230, -350, 180, 280);
    ctx.lineWidth = 10;
    ctx.strokeStyle = "#fffefa";
    for (let n = -900; n < 900; n += 110) {
      ctx.beginPath();
      ctx.moveTo(n, -900);
      ctx.lineTo(n-320, 900);
      ctx.moveTo(-900, n);
      ctx.lineTo(900, n+110);
      ctx.stroke();
    }
    ctx.fillStyle = "#99cdda";
    ctx.beginPath();
    ctx.moveTo(340, -900);
    ctx.bezierCurveTo(30, -160, 320, -130, 260, 40);
    ctx.bezierCurveTo(180, 150, 160, 450, 330, 900);
    ctx.lineTo(1400, 900);
    ctx.lineTo(1400, -900);
    ctx.fill();
    ctx.fillStyle = "#d19b72";
    ctx.fillRect(230, -28, 150, 18);
    ctx.fillRect(358, -42, 24, 48);
    ctx.font = "italic 24px Georgia";
    ctx.fillStyle = "#346c83";
    ctx.fillText("East Bay", 315, 130);
    const locations = [[-245,-45], [50,110], [340,-20]];
    pins.forEach((pin, i) => {
      const [x,y] = locations[i];
      pin.style.left = `${50 + (x-center[0])*scale/9.6}%`;
      pin.style.top = `${50 + (y-center[1])*scale/5}%`;
    });
    $(".scale", root).textContent = `Level ${level} · ${Math.round(300/scale)} m`;
  }
  function pan(dx, dy) {
    center = [Math.max(-300, Math.min(380, center[0] + dx)), Math.max(-160, Math.min(160, center[1] + dy))];
    draw();
    send("pan", center);
  }
  function zoom(step) {
    level = Math.min(3, Math.max(1, level + step));
    draw();
    send("zoom", level);
  }
  const [east, plus, minus] = all(".controls button", root);
  east.onclick = () => pan(210, 0);
  plus.onclick = () => zoom(1);
  minus.onclick = () => zoom(-1);
  canvas.onpointerdown = e => {
    start = [e.clientX, e.clientY];
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointercancel = () => start = null;
  canvas.onpointerup = e => {
    if (!start) return;
    const scale = 1.5 ** (level - 1);
    pan(Math.round((start[0]-e.clientX)*960/canvas.clientWidth/scale),
        Math.round((start[1]-e.clientY)*500/canvas.clientHeight/scale));
    start = null;
  };
  canvas.onwheel = e => { e.preventDefault(); zoom(e.deltaY < 0 ? 1 : -1); };
  for (const pin of pins) pin.onclick = () => {
    card.textContent = pin.innerText;
    card.hidden = false;
    for (const item of pins) item.setAttribute("aria-pressed", pin === item);
    send("select", card.textContent);
  };
  draw();
  return () => ({center, level, selected: card.textContent});
}

export function studioView(root, {button, heading, send, $, all}) {
  root.innerHTML = heading("Studio", "Test source") + `<div class="split">
    <div class="paper stack">
      <canvas width="384" height="216" aria-label="Test pattern"></canvas>
      <div class="transport">${["Start", "Retry", "Stop"].map(name =>
        button(name, name, 'class="primary" hidden')).join("")}<span role="status"></span></div>
    </div>
    <div class="paper stack"><h2>Library</h2><div class="clips"></div>
      <strong data-result role="status"></strong></div></div>
    <dialog role="alertdialog" aria-labelledby="warning"><h2 id="warning">Source unavailable</h2>
      <p>The test source needs to reconnect.</p>${button("Dismiss")}</dialog>`;
  const canvas = $("canvas", root), ctx = canvas.getContext("2d"), library = $(".clips", root);
  const [start, retry, stop, dismiss] = all("button", root);
  const dialog = $("dialog", root), label = $(".transport span", root);
  let stage = "idle", recorder, timer, frame = 0;
  function pattern() {
    ctx.fillStyle = "#172e40";
    ctx.fillRect(0, 0, 384, 216);
    for (let i = 0; i < 12; i++) {
      const h = 26 + Math.round(55 * (1 + Math.sin(i * 0.59 + frame / 5)));
      ctx.fillStyle = i % 4 ? "#7cd8bd" : "#f4b25d";
      ctx.fillRect(22 + i * 29, 108 - h/2, 19, h);
    }
    frame++;
  }
  pattern();
  start.hidden = false;
  label.textContent = "Preview";
  start.onclick = () => {
    stage = "alert";
    dialog.showModal();
    send("failed-start");
  };
  dialog.oncancel = e => e.preventDefault();
  dismiss.onclick = () => {
    dialog.close();
    start.hidden = true;
    stage = "connecting";
    label.textContent = "Connecting…";
    send("dismiss");
    requestAnimationFrame(() => {
      stage = "ready";
      label.textContent = "Source ready";
      retry.hidden = false;
      send("source-ready");
    });
  };
  retry.onclick = () => {
    retry.hidden = true;
    const stream = canvas.captureStream(12);
    recorder = new MediaRecorder(stream, {mimeType: "video/webm;codecs=vp8", videoBitsPerSecond: 180000});
    const chunks = [];
    recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = async () => {
      clearInterval(timer);
      for (const track of stream.getTracks()) track.stop();
      const reader = new FileReader();
      reader.onload = async () => {
        const {file} = await send("finalize", reader.result.split(",")[1]);
        const clip = document.createElement("video");
        clip.muted = true;
        clip.controls = true;
        clip.playsInline = true;
        clip.src = file;
        library.append(clip);
        // Reopen the server's copy and actually decode it. A filename alone is insufficient.
        clip.onended = () => {
          if (!clip.videoWidth || clip.played.length === 0) return;
          stage = "saved";
          label.textContent = "Stopped";
          $("[data-result]", root).textContent = "1 recording saved";
        };
        await clip.play();
      };
      reader.readAsDataURL(new Blob(chunks, {type: "video/webm"}));
    };
    recorder.start();
    timer = setInterval(() => {
      pattern();
      if (frame >= 6 && stage === "recording") stop.hidden = false;
    }, 80);
    stage = "recording";
    label.textContent = "Recording";
    send("retry");
  };
  stop.onclick = () => {
    stage = "finalizing";
    stop.hidden = true;
    label.textContent = "Saving…";
    recorder.stop();
    send("stop");
  };
  return () => ({
    stage, active: recorder?.state === "recording", count: library.childElementCount,
    played: !!$("video", library)?.played.length
  });
}
