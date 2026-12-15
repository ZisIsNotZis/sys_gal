/* 雨停之前 — entirely synthesized, offline Web Audio score. */
(() => {
  'use strict';

  const scenes = {
    title:  { root: 146.83, chord: [0, 3, 7, 10], air: .18, rain: .34, pace: 1 },
    porch:  { root: 130.81, chord: [0, 3, 7, 9],  air: .23, rain: .48, pace: .92 },
    street: { root: 164.81, chord: [0, 4, 7, 11], air: .13, rain: .28, pace: 1.08 },
    room:   { root: 110.00, chord: [0, 3, 7, 10], air: .12, rain: .2, pace: .82 },
    tense:  { root: 123.47, chord: [0, 1, 7, 10], air: .1, rain: .42, pace: .88 },
    dawn:   { root: 146.83, chord: [0, 4, 7, 9],  air: .2, rain: .12, pace: .96 },
    end:    { root: 130.81, chord: [0, 3, 7, 9],  air: .16, rain: .08, pace: .74 }
  };
  // A deliberately spacious 24-note phrase. Rests are part of its shape.
  const phrase = [0, null, 7, 10, null, 7, 3, null, 5, 7, null, 10,
    12, null, 10, 7, null, 5, 3, null, 7, null, 3, null];
  const beat = 1.12;
  let ctx, master, music, rainGain, rainSource, rainFilter, timer;
  let current = null, level = 0, step = 0, disposed = false;
  const voices = new Set();

  function audio() {
    if (ctx) return ctx;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
    master = ctx.createGain(); master.gain.value = 0;
    music = ctx.createGain(); music.gain.value = 0;
    rainGain = ctx.createGain(); rainGain.gain.value = 0;
    rainFilter = ctx.createBiquadFilter(); rainFilter.type = 'lowpass'; rainFilter.frequency.value = 1900;
    rainSource = ctx.createBufferSource();
    const buffer = ctx.createBuffer(1, Math.floor(ctx.sampleRate * 6), ctx.sampleRate);
    const data = buffer.getChannelData(0);
    // Soft, band-limited rain-like noise with slow swells; no asset or network.
    let low = 0;
    for (let i = 0; i < data.length; i++) {
      low = low * .94 + (Math.random() * 2 - 1) * .06;
      const swell = .72 + .28 * Math.sin(i / ctx.sampleRate * Math.PI * 2 / 4.7);
      data[i] = ((Math.random() * 2 - 1) * .22 + low * .85) * swell;
    }
    rainSource.buffer = buffer; rainSource.loop = true;
    rainSource.connect(rainFilter).connect(rainGain).connect(master);
    rainSource.start();
    music.connect(master); master.connect(ctx.destination);
    return ctx;
  }

  function ramp(param, value, seconds = 1.8) {
    if (!ctx || !param) return;
    const now = ctx.currentTime;
    param.cancelScheduledValues(now);
    param.setTargetAtTime(value, now, Math.max(.015, seconds / 4));
  }

  function voice(freq, at, dur, type, volume, dest, filterHz) {
    if (!ctx || disposed) return;
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    const filter = ctx.createBiquadFilter();
    osc.type = type; osc.frequency.setValueAtTime(freq, at);
    filter.type = 'lowpass'; filter.frequency.setValueAtTime(filterHz || 2400, at);
    gain.gain.setValueAtTime(.0001, at);
    gain.gain.exponentialRampToValueAtTime(Math.max(.0002, volume), at + .04);
    gain.gain.setTargetAtTime(.0001, at + dur * .58, Math.max(.04, dur * .14));
    osc.connect(filter).connect(gain).connect(dest || music);
    osc.start(at); osc.stop(at + dur + 1.1);
    voices.add(osc);
    osc.onended = () => { voices.delete(osc); osc.disconnect(); filter.disconnect(); gain.disconnect(); };
  }

  function playStep() {
    if (!ctx || !current || !level || disposed) return;
    const s = scenes[current], now = ctx.currentTime + .04;
    const unit = beat * s.pace;
    const bar = Math.floor(step / 8);
    // Slow arpeggio, changing inversion every two bars; low notes remain gentle.
    const chord = s.chord;
    const chordDegree = chord[(step + Math.floor(step / 8)) % chord.length];
    const octave = step % 8 === 0 ? .5 : 1;
    const bassFreq = s.root * Math.pow(2, (bar % 3 === 2 ? -2 : 0) / 12);
    voice(bassFreq * octave, now, unit * 1.65, 'triangle', .018 * level, music, 700);
    if (step % 2 === 0) {
      const arps = [0, 7, 3, 10, 5, 12, 7, 3];
      const n = chordDegree + arps[(step / 2) % arps.length | 0];
      voice(s.root * Math.pow(2, n / 12), now, unit * 1.35, 'sine', .022 * level, music, 1600);
    }
    const note = phrase[step % phrase.length];
    if (note !== null && step % 3 !== 1) {
      // The small, rising-and-returning motif is the score's remembered thread.
      const variation = current === 'tense' ? -1 : current === 'dawn' ? 2 : 0;
      voice(s.root * 2 * Math.pow(2, (note + variation) / 12), now,
        unit * (note === 12 ? 1.8 : 1.15), 'sine', .031 * level, music, 2600);
    }
    step++;
  }

  function set(scene, amount) {
    if (!scenes[scene]) return;
    const nextLevel = amount === undefined ? level : Math.max(0, Math.min(1, Number(amount) || 0));
    if (!ctx && !nextLevel) return;
    if (current === scene && nextLevel === level) {
      if (level && ctx.state === 'suspended') ctx.resume().catch(() => {});
      return;
    }
    if (!audio()) return;
    disposed = false;
    if (ctx.state === 'suspended') ctx.resume().catch(() => {});
    const changed = current !== scene;
    current = scene; level = nextLevel;
    const s = scenes[scene];
    ramp(master.gain, level * .72, 1.5);
    ramp(music.gain, level ? .82 : 0, 1.4);
    ramp(rainGain.gain, level * s.rain * .16, 2.4);
    rainFilter.frequency.setTargetAtTime(scene === 'room' ? 1100 : 1900, ctx.currentTime, .8);
    if (changed) {
      step = 0;
      if (timer) clearInterval(timer);
      timer = setInterval(playStep, beat * s.pace * 1000);
      playStep();
    }
  }

  function blip(freq, duration, wave, gain, endFreq) {
    if (!audio()) return;
    if (ctx.state === 'suspended') ctx.resume().catch(() => {});
    const now = ctx.currentTime + .005;
    const osc = ctx.createOscillator(), g = ctx.createGain(), f = ctx.createBiquadFilter();
    osc.type = wave || 'sine'; osc.frequency.setValueAtTime(freq, now);
    if (endFreq) osc.frequency.exponentialRampToValueAtTime(endFreq, now + duration);
    f.type = 'lowpass'; f.frequency.value = wave === 'triangle' ? 1500 : 4200;
    g.gain.setValueAtTime(.0001, now); g.gain.exponentialRampToValueAtTime(gain, now + .012);
    g.gain.exponentialRampToValueAtTime(.0001, now + duration);
    osc.connect(f).connect(g).connect(master); osc.start(now); osc.stop(now + duration + .04);
    osc.onended = () => { osc.disconnect(); f.disconnect(); g.disconnect(); };
  }

  function cue(name) {
    const c = audio(); if (!c) return;
    const v = level;
    if (v === 0) return;
    switch (name) {
      case 'click': blip(840, .045, 'sine', .018 * v, 610); break;
      case 'tape': blip(310, .19, 'triangle', .036 * v, 175); break;
      case 'bell': blip(1318.5, 1.15, 'sine', .045 * v, 1312); blip(1760, .82, 'sine', .018 * v, 1754); break;
      case 'scissors': blip(2400, .075, 'triangle', .022 * v, 850); blip(1900, .06, 'sine', .012 * v, 1300); break;
      case 'sewing': blip(150, .24, 'triangle', .033 * v, 95); break;
      case 'knock': blip(125, .11, 'triangle', .055 * v, 68); setTimeout(() => blip(110, .12, 'triangle', .045 * v, 62), 190); break;
      case 'rain': {
        if (!c) break;
        const old = rainGain.gain.value;
        ramp(rainGain.gain, Math.max(old, .11 * v), .18);
        setTimeout(() => { if (rainGain && ctx) ramp(rainGain.gain, level * (current ? scenes[current].rain : 0) * .16, 1.5); }, 2400);
        break;
      }
    }
  }

  function stop() {
    if (!ctx || disposed) return;
    disposed = true; current = null; level = 0;
    if (timer) clearInterval(timer); timer = null;
    ramp(master.gain, 0, .35);
    setTimeout(() => {
      if (!ctx || !disposed) return;
      for (const osc of voices) { try { osc.stop(); } catch (_) {} }
      voices.clear();
      try { rainSource.stop(); } catch (_) {}
      ctx.close().catch(() => {});
      ctx = master = music = rainGain = rainSource = rainFilter = null;
    }, 500);
  }

  document.addEventListener('visibilitychange', () => {
    if (!ctx) return;
    if (document.hidden) ctx.suspend().catch(() => {});
    else if (!disposed && level > 0) ctx.resume().catch(() => {});
  });
  window.score = { set, cue, stop };
})();
