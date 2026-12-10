"use strict";

// DOM/controller regression only. Requires jsdom (e.g. via NODE_PATH).
// This does not emulate Safari policy, decode audio, or verify audible output.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM, VirtualConsole } = require("jsdom");

const staticDir = path.join(__dirname, "../static");
const html = fs.readFileSync(path.join(staticDir, "index.html"), "utf8");
const script = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");
const errors = [], playCalls = [], oscillators = [], checks = [];
let inGesture = false, playMode = "resolve", rejectPending = null, resumeMode = "resolve";
const virtualConsole = new VirtualConsole();
virtualConsole.on("jsdomError", (error) => errors.push(error.message));
const dom = new JSDOM(html, {
  url: "https://studio.example/", runScripts: "outside-only",
  pretendToBeVisual: true, virtualConsole,
});
const w = dom.window, d = w.document;
w.addEventListener("error", (event) => errors.push(event.message));
w.HTMLElement.prototype.scrollIntoView = function () {};
w.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
w.HTMLDialogElement.prototype.close = function () { this.open = false; };
Object.defineProperty(w.HTMLMediaElement.prototype, "paused", { get() { return this._paused !== false; } });
Object.defineProperty(w.HTMLMediaElement.prototype, "ended", { get() { return this._ended === true; } });
Object.defineProperty(w.HTMLMediaElement.prototype, "duration", { get() { return this._duration ?? 12; } });
Object.defineProperty(w.HTMLMediaElement.prototype, "error", { get() { return this._error || null; } });
w.HTMLMediaElement.prototype.load = function () {
  this._paused = true;
  this._ended = false;
  this._error = null;
  this.currentTime = 0;
  this.playbackRate = 1;
};
w.HTMLMediaElement.prototype.pause = function () {
  this._paused = true;
  this.dispatchEvent(new w.Event("pause"));
};
w.HTMLMediaElement.prototype.play = function () {
  playCalls.push({ source: this.getAttribute("src"), inGesture });
  if (playMode === "blocked") return Promise.reject(new w.DOMException("Blocked", "NotAllowedError"));
  if (playMode === "aborted") return Promise.reject(new w.DOMException("Interrupted", "AbortError"));
  this._paused = false;
  this.dispatchEvent(new w.Event("play"));
  if (playMode === "pending") return new Promise((resolve, reject) => { rejectPending = reject; });
  this.dispatchEvent(new w.Event("playing"));
  return Promise.resolve();
};
class FakeAudioContext {
  state = "running";
  currentTime = 0;
  destination = {};
  resume() { return resumeMode === "reject" ? Promise.reject(new Error("Suspended")) : Promise.resolve(); }
  createGain() { return { gain: {value: 1, setValueAtTime() {}, exponentialRampToValueAtTime() {}}, connect() {}, disconnect() {} }; }
  createOscillator() {
    const oscillator = { frequency: {value: 0}, stops: [], connect() {}, disconnect() {}, start() {}, stop(time) { this.stops.push(time); }, addEventListener() {} };
    oscillators.push(oscillator);
    return oscillator;
  }
}
w.AudioContext = FakeAudioContext;

function project(id) {
  return {
    id, title: "Playback fixture", status: "ready", revision: 1, transposition: 0,
    settings: {tuning: "standard", capo: 0}, history_count: 0,
    analysis: {duration: 12, bpm: 120, key: {root: "A", mode: "major", label: "A"},
      notes: [{id: "n1", start: 0, end: 0.5, midi: 64, string: 1, fret: 0, confidence: 0.8}], chords: [], warnings: []},
    // Guitar deliberately precedes original to catch the old default behavior.
    media: [{name: "guitar", label: "Gitar", url: `/api/projects/${id}/audio/guitar`},
      {name: "original", label: "Audio asli", url: `/api/projects/${id}/audio/original`}],
  };
}
w.fetch = async (url) => {
  let data;
  if (url === "/api/status") data = {capabilities: {ffmpeg: true, demucs: true, youtube: true}};
  else if (url === "/api/projects") data = [project("p1"), project("p2")];
  else if (url === "/api/projects/p1") data = project("p1");
  else if (url === "/api/projects/p2") data = project("p2");
  else throw new Error(`Unexpected request: ${url}`);
  return {ok: true, status: 200, text: async () => JSON.stringify(data)};
};
const $ = (id) => d.getElementById(id);
const flush = async () => { for (let i = 0; i < 3; i++) await new Promise((resolve) => setTimeout(resolve, 0)); };
function gesture(callback) { inGesture = true; try { callback(); } finally { inGesture = false; } }
function selectSource(name) { gesture(() => { $("audio-source").value = name; $("audio-source").dispatchEvent(new w.Event("change")); }); }

(async () => {
  w.eval(script);
  await flush();
  d.querySelector('[data-project="p1"]').click();
  await flush();
  const audio = $("audio");
  assert.equal($("audio-source").value, "original");
  assert.match(audio.getAttribute("src"), /\/original\?semitones=0$/);
  assert.equal(playCalls.length, 0);
  checks.push("Initial project selects original audio and stays paused");

  assert.equal(d.querySelectorAll("audio").length, 1);
  assert.equal(audio.controls, true);
  assert.equal($("native-player").open, false);
  assert.match(d.querySelector('script[src]').src, /\?v=20261210-player1$/);
  assert.match(d.querySelector('link[rel="stylesheet"]').href, /\?v=20261210-player1$/);
  checks.push("Single shared audio element; native controls available in closed disclosure; asset URLs versioned");

  selectSource("guitar");
  assert.equal($("audio-source").value, "guitar");
  assert.equal(playCalls.length, 0);
  checks.push("Changing a paused source does not autoplay");

  gesture(() => $("play-button").click());
  assert.equal(playCalls.length, 1);
  assert.equal(playCalls[0].inGesture, true);
  await flush();
  checks.push("Main Play invokes media play synchronously within the click");

  audio.currentTime = 4;
  $("playback-speed").value = "0.75";
  $("playback-speed").dispatchEvent(new w.Event("change"));
  const beforeSwitch = playCalls.length;
  selectSource("original");
  assert.equal(playCalls.length, beforeSwitch + 1);
  assert.equal(playCalls.at(-1).inGesture, true);
  assert.equal(audio.playbackRate, 0.75);
  audio.dispatchEvent(new w.Event("loadedmetadata"));
  assert.equal(playCalls.length, beforeSwitch + 1);
  assert.equal(audio.currentTime, 4);
  await flush();
  checks.push("Playing source switch requests play in gesture, restores position, preserves speed, and does not replay on metadata");

  audio.pause();
  audio.currentTime = 12;
  audio._ended = true;
  const beforeFinishedSwitch = playCalls.length;
  selectSource("guitar");
  audio.dispatchEvent(new w.Event("loadedmetadata"));
  assert.equal(audio.currentTime, 0);
  assert.equal(playCalls.length, beforeFinishedSwitch);
  checks.push("Switching after ended resets to zero before load clears ended, without autoplay");

  // Regression for the old duration - 0.01 clamp, which no longer reports ended.
  audio.currentTime = 11.99;
  audio._ended = false;
  selectSource("original");
  audio.dispatchEvent(new w.Event("loadedmetadata"));
  assert.equal(audio.currentTime, 0);
  assert.equal(playCalls.length, beforeFinishedSwitch);
  checks.push("Switching from the artificial last-0.01-second tail resets to zero");

  audio.currentTime = 6;
  selectSource("guitar");
  audio.dispatchEvent(new w.Event("loadedmetadata"));
  assert.equal(audio.currentTime, 6);
  assert.equal(playCalls.length, beforeFinishedSwitch);
  checks.push("Paused midtrack source switches preserve position rather than always rewinding");

  audio.pause();
  playMode = "blocked";
  gesture(() => $("play-button").click());
  await flush();
  assert.equal($("native-player").open, true);
  assert.equal($("audio-message").dataset.error, "NotAllowedError");
  assert.match($("audio-message").textContent, /belum mengizinkan/);
  checks.push("Playback permission rejection opens native controls with specific guidance");

  $("native-player").open = false;
  playMode = "pending";
  gesture(() => $("play-button").click());
  const oldReject = rejectPending;
  playMode = "resolve";
  selectSource("guitar");
  await flush();
  oldReject(new w.DOMException("Old source blocked", "NotAllowedError"));
  await flush();
  assert.equal($("native-player").open, false);
  assert.equal($("audio-message").hidden, true);
  checks.push("A stale rejected play promise cannot overwrite the new source state");

  audio.pause();
  playMode = "aborted";
  gesture(() => $("play-button").click());
  await flush();
  assert.equal($("native-player").open, false);
  assert.equal($("audio-message").hidden, true);
  checks.push("Expected playback interruption does not create a false error");

  playMode = "resolve";
  audio._error = {code: 2};
  audio.dispatchEvent(new w.Event("error"));
  assert.equal($("audio-message").dataset.error, "MEDIA_ERROR_2");
  assert.match($("audio-message").textContent, /gagal dimuat dari studio/);
  gesture(() => $("play-button").click());
  await flush();
  assert.equal($("audio-message").hidden, true);
  checks.push("Media network errors are distinct and successful playback clears the warning");

  audio.muted = true;
  audio.dispatchEvent(new w.Event("volumechange"));
  audio.dispatchEvent(new w.Event("canplay"));
  assert.match($("audio-message").textContent, /disenyapkan/);
  assert.equal(audio.muted, true);
  audio.muted = false;
  audio.volume = 0;
  audio.dispatchEvent(new w.Event("volumechange"));
  assert.match($("audio-message").textContent, /disenyapkan/);
  assert.equal(audio.volume, 0);
  audio.volume = 0.5;
  audio.dispatchEvent(new w.Event("volumechange"));
  assert.equal($("audio-message").hidden, true);
  assert.equal(audio.volume, 0.5);
  checks.push("Muted or zero-volume media is explained without overriding user volume preferences");

  audio.pause();
  audio.currentTime = 0;
  gesture(() => $("tab-synth").click());
  await flush();
  assert(oscillators.length > 0);
  assert.match($("tab-synth").textContent, /Hentikan/);
  // Native controls also produce the common media play event.
  audio.dispatchEvent(new w.Event("play"));
  assert(oscillators.at(-1).stops.includes(undefined));
  assert.equal($("tab-synth").textContent, "▶ Suara tab");
  checks.push("Native audio play stops the tab synthesizer to prevent overlapping sound");

  resumeMode = "reject";
  gesture(() => $("tab-synth").click());
  await flush();
  assert.match($("toast").textContent, /belum dapat dimulai/);
  checks.push("Synth activation rejection is handled with feedback");

  d.querySelector('[data-project="p2"]').click();
  await flush();
  assert.equal($("audio-source").value, "original");
  checks.push("A guitar choice from another project does not override the new project's original default");
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({passed: checks.length, checks, js_errors: errors,
    limitation: "DOM/controller tests with mocked media and fetch; no audible-output or real Safari verification."}, null, 2));
  dom.window.close();
})().catch((error) => {
  console.error(error.stack);
  console.error(JSON.stringify({js_errors: errors, playCalls}));
  dom.window.close();
  process.exitCode = 1;
});
