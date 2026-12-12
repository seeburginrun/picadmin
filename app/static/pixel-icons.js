// Picade: small pixel-art icons for each RetroPie system, drawn as inline SVG (16x16 grid).
// Original art: generic device silhouettes (cartridge, handheld, cabinet, computer, disc,
// joystick, floppy, vector screen) in each system's own colours; no makers' logos.
// window.PixelIcons.svg(system, sizePx) -> an <svg> element (decorative, aria-hidden).
(function () {
  'use strict';
  // B body, A accent, D dark detail, W screen/light; "." is empty
  const SHAPES = {
    cart: [
      '................', '................', '..BBBBBBBBBBBB..', '..BAAAAAAAAAAB..', '..BAWWWWWWWWAB..',
      '..BAWWWWWWWWAB..', '..BAWWWWWWWWAB..', '..BAAAAAAAAAAB..', '..BBBBBBBBBBBB..', '..BDDBBBBBBDDB..',
      '..BBBBBBBBBBBB..', '...BBBBBBBBBB...', '...BDBDBDBDBD...', '................', '................', '................'],
    handheld: [
      '....BBBBBBBB....', '....BDDDDDDB....', '....BDWWWWDB....', '....BDWWWWDB....', '....BDWWWWDB....',
      '....BDDDDDDB....', '....BBBBBBBB....', '....BBDBBBBB....', '....BDDDBBAB....', '....BBDBBABB....',
      '....BBBBBBBB....', '....BBBDBDBB....', '....BBBBBBBB....', '.....BBBBBB.....', '................', '................'],
    wide: [
      '................', '................', '................', '..BBBBBBBBBBBB..', '.BBBBDDDDDDBBBB.',
      '.BDBBDWWWWDBBAB.', '.DDDBDWWWWDBABB.', '.BDBBDWWWWDBBBB.', '.BBBBDDDDDDBBBB.', '..BBBBBBBBBBBB..',
      '................', '................', '................', '................', '................', '................'],
    cabinet: [
      '....BBBBBBBB....', '....BAAAAAAB....', '....BBBBBBBB....', '....BDDDDDDB....', '....BDWWWWDB....',
      '....BDWWWWDB....', '....BDDDDDDB....', '...BBBBBBBBBB...', '...BADBBBAABB...', '....BBBBBBBB....',
      '....BBBBBBBB....', '....BBDDDDBB....', '....BBBBBBBB....', '....BBBBBBBB....', '................', '................'],
    computer: [
      '..BBBBBBBBBBBB..', '..BDDDDDDDDDDB..', '..BDWWWWWWWWDB..', '..BDWWWWWWWWDB..', '..BDWWWWWWWWDB..',
      '..BDDDDDDDDDDB..', '..BBBBBBBBBBBB..', '......BBBB......', '.AAAAAAAAAAAAAA.', '.ADADADADADADAA.',
      '.AADADADADADADA.', '.AAAAAAAAAAAAAA.', '................', '................', '................', '................'],
    disc: [
      '.....BBBBBB.....', '...BBWWWWWWBB...', '..BWWWWWWWWWWB..', '.BWWWAAAAAAWWWB.', '.BWWAAAAAAAAWWB.',
      'BWWAAAD..DAAAWWB', 'BWWAAA....AAAWWB', 'BWWAAA....AAAWWB', 'BWWAAAD..DAAAWWB', '.BWWAAAAAAAAWWB.',
      '.BWWWAAAAAAWWWB.', '..BWWWWWWWWWWB..', '...BBWWWWWWBB...', '.....BBBBBB.....', '................', '................'],
    joystick: [
      '................', '.......DD.......', '......DDDD......', '.......DD.......', '.......DD.......',
      '.......DD.......', '......AAAA......', '..BBBBBBBBBBBB..', '.BBBBBBBBBBBBBB.', '.BAABBBBBBBBBBB.',
      '.BAABBBBBBBBBBB.', '.BBBBBBBBBBBBBB.', '..BBBBBBBBBBBB..', '................', '................', '................'],
    floppy: [
      '..BBBBBBBBBBBB..', '..BBBDDDDDDBBB..', '..BBBDDDDDDBBB..', '..BBBDDDDWDBBB..', '..BBBBBBBBBBBB..',
      '..BWWWWWWWWWWB..', '..BWAAAAAAAAWB..', '..BWWWWWWWWWWB..', '..BWAAAAAAWWWB..', '..BWWWWWWWWWWB..',
      '..BBBBBBBBBBBB..', '................', '................', '................', '................', '................'],
    vector: [
      '...BBBBBBBBBB...', '...BDDDDDDDDB...', '...BDDDWDDDDB...', '...BDDWDWDDDB...', '...BDWDDDWDDB...',
      '...BDDDDDDDDB...', '...BDDWWWWDDB...', '...BDDDDDDDDB...', '...BDDDDDDDDB...', '...BBBBBBBBBB...',
      '....BBBBBBBB....', '..AAAAAAAAAAAA..', '..AAAAAAAAAAAA..', '................', '................', '................'],
  };
  // system -> [shape, body, accent, dark, light]
  const SYS = {
    nes: ['cart', '#8a8a8a', '#c4302b', '#333', '#e8e8e8'], snes: ['cart', '#b8b8c8', '#5b4ea8', '#444', '#eee'],
    megadrive: ['cart', '#2b2b2b', '#d23a3a', '#000', '#bbb'], genesis: ['cart', '#2b2b2b', '#d23a3a', '#000', '#bbb'],
    mastersystem: ['cart', '#1f1f1f', '#e03c3c', '#555', '#ddd'], 'sg-1000': ['cart', '#262626', '#e85a5a', '#555', '#ccc'],
    pcengine: ['cart', '#e8e8e8', '#e60012', '#888', '#333'], n64: ['cart', '#4a4a4a', '#2aa876', '#222', '#ccc'],
    coleco: ['cart', '#333', '#6cc8ff', '#111', '#ccc'], channelf: ['cart', '#c9902a', '#333', '#5a3a10', '#f4e2b0'],
    gb: ['handheld', '#c9c3b6', '#8b1e4a', '#555', '#8bac0f'], gbc: ['handheld', '#7b4bb5', '#f2c230', '#3a2560', '#9bbc0f'],
    gba: ['wide', '#4b3a9a', '#e6e6e6', '#251c52', '#9cf'], gamegear: ['wide', '#2a2a2a', '#3a7bd5', '#111', '#9fc'],
    atarilynx: ['wide', '#333', '#ff9a1f', '#111', '#bdf'], ngp: ['wide', '#222', '#e33', '#000', '#cdd'],
    ngpc: ['wide', '#1f5aa8', '#e33', '#0d2c55', '#cdf'],
    arcade: ['cabinet', '#2b2b6b', '#f2c230', '#111', '#8cf'], fba: ['cabinet', '#6a1010', '#ffcc00', '#200', '#fdc'],
    'mame-libretro': ['cabinet', '#3a3a3a', '#33ccff', '#111', '#cfe'], neogeo: ['cabinet', '#222', '#d4af37', '#000', '#fe8'],
    atari2600: ['joystick', '#6b4423', '#e33', '#222', '#ddd'], atari5200: ['joystick', '#2a2a2a', '#c8a050', '#111', '#ddd'],
    atari7800: ['joystick', '#3a3a3a', '#e33', '#111', '#ddd'],
    atari800: ['computer', '#c8b89a', '#5a4630', '#333', '#4a7bd5'], zxspectrum: ['computer', '#222', '#e33', '#000', '#2ad'],
    amstradcpc: ['computer', '#3a3a3a', '#3fa34d', '#111', '#2b9'], msx: ['computer', '#333', '#7fb8e8', '#111', '#cde'],
    psx: ['disc', '#8a8a8a', '#5a5a5a', '#222', '#e4e4e4'], segacd: ['disc', '#222', '#3399ff', '#000', '#bbb'],
    fds: ['floppy', '#b33', '#f2c230', '#511', '#eee'], vectrex: ['vector', '#222', '#444', '#000', '#9ff'],
  };
  const DEFAULT = ['cart', '#6b7280', '#9ca3af', '#374151', '#e5e7eb'];
  const NS = 'http://www.w3.org/2000/svg';

  function svg(system, size) {
    const [shape, b, a, d, w] = SYS[system] || DEFAULT;
    const fill = { B: b, A: a, D: d, W: w };
    const el = document.createElementNS(NS, 'svg');
    el.setAttribute('viewBox', '0 0 16 16');
    el.setAttribute('width', size || 24); el.setAttribute('height', size || 24);
    el.setAttribute('shape-rendering', 'crispEdges');
    el.setAttribute('aria-hidden', 'true'); el.setAttribute('focusable', 'false');
    el.classList.add('pixel-icon');
    SHAPES[shape].forEach((row, y) => {
      let x = 0;
      while (x < 16) {                       // one rect per run of the same colour
        const c = row[x];
        let run = 1;
        while (x + run < 16 && row[x + run] === c) run++;
        if (c !== '.') {
          const r = document.createElementNS(NS, 'rect');
          r.setAttribute('x', x); r.setAttribute('y', y); r.setAttribute('width', run); r.setAttribute('height', 1);
          r.setAttribute('fill', fill[c]);
          el.append(r);
        }
        x += run;
      }
    });
    return el;
  }
  window.PixelIcons = { svg, systems: Object.keys(SYS) };
})();
