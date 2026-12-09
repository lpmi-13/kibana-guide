import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

function loadClass(path, name) {
  const source = fs.readFileSync(new URL(path, import.meta.url), 'utf8');
  return new Function(`${source}\nreturn ${name};`)();
}

const Panel = loadClass('../src/ui/coach-panel.js', 'IncidentCoachPanel');
const Briefing = loadClass('../src/ui/incident-briefing.js', 'IncidentBriefing');
const Debrief = loadClass('../src/ui/debrief.js', 'IncidentDebrief');
// The card, the briefing and the debriefs share one shadow root, so one set of tokens.
const styles = [Panel.styles, Briefing.styles, Debrief.styles].join('\n');

// The declarations of the rule that starts with `selector {`.
function rule(selector) {
  const start = styles.indexOf(`${selector} {`);
  assert.ok(start >= 0, `no rule for ${selector}`);
  const open = start + selector.length + 2;
  return styles.slice(open, styles.indexOf('}', open));
}

function properties(selector) {
  return Object.fromEntries([...rule(selector).matchAll(/(--[\w-]+)\s*:\s*([^;]+)/g)].map(([, name, value]) => [name, value.trim()]));
}

const themes = {light: properties(':host'), dark: {...properties(':host'), ...properties(':host([data-theme="dark"])')}};

// WCAG 2.x relative luminance and contrast ratio; a colour with alpha is laid over `under` first.
function rgb(hex, under = '#ffffff') {
  let value = hex.replace('#', '');
  if (value.length === 3 || value.length === 4) value = [...value].map(digit => digit + digit).join('');
  const channels = [0, 2, 4].map(index => parseInt(value.slice(index, index + 2), 16));
  const alpha = value.length === 8 ? parseInt(value.slice(6), 16) / 255 : 1;
  if (alpha === 1) return channels;
  const base = rgb(under);
  return channels.map((channel, index) => channel * alpha + base[index] * (1 - alpha));
}

function luminance(channels) {
  const [r, g, b] = channels.map(channel => {
    const c = channel / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(foreground, background) {
  const back = rgb(background);
  const [high, low] = [luminance(rgb(foreground, background)), luminance(back)].sort((a, b) => b - a);
  return (high + 0.05) / (low + 0.05);
}

const resolve = (theme, value) => (value.startsWith('--') ? themes[theme][value] : value);

test('the coach takes Kibana\'s theme from its theme tag, and the OS only without one', () => {
  assert.equal(Panel.kibanaTheme({__kbnThemeTag__: 'borealisdark'}), 'dark');
  assert.equal(Panel.kibanaTheme({__kbnThemeTag__: 'borealislight'}), 'light');
  assert.equal(Panel.kibanaTheme({__kbnThemeTag__: 'v8dark'}), 'dark');
  // Dark mode switched off in Kibana keeps the coach light on an OS in dark mode.
  assert.equal(Panel.kibanaTheme({__kbnThemeTag__: 'borealislight', matchMedia: () => ({matches: true})}), 'light');
  assert.equal(Panel.kibanaTheme({matchMedia: query => ({matches: query === '(prefers-color-scheme: dark)'})}), 'dark');
  assert.equal(Panel.kibanaTheme({matchMedia: () => ({matches: false})}), 'light');
  assert.equal(Panel.kibanaTheme({}), 'light');
});

test('nothing the coach paints is left to the browser\'s colour scheme', () => {
  // Kibana's pages declare color-scheme "light dark", so a colour left unset follows the OS: in dark
  // mode the buttons' text turned white on their light fill, and a debrief dialog dark behind dark text.
  assert.match(rule(':host'), /all: initial; color-scheme: light;/);
  assert.match(rule(':host([data-theme="dark"])'), /^ color-scheme: dark;/);
  assert.match(rule('button'), /background:var\(--ic-button\);color:var\(--ic-text\)/);
  assert.match(rule('label { display:block;font-weight:650;margin-top:10px; } input,select,textarea'), /background:var\(--ic-field\);color:var\(--ic-text\)/);
  assert.match(rule('dialog.incident-debrief'), /background:var\(--ic-surface\);color:var\(--ic-text\)/);
  assert.match(rule('dialog.guided-debrief'), /background:var\(--ic-dialog\)/);
  assert.match(rule('dialog.incident-briefing'), /background:var\(--ic-dialog\);color:var\(--ic-text\)/);
});

test('every colour token the coach uses is set for both themes', () => {
  const used = new Set([...styles.matchAll(/var\((--ic-[\w-]+)\)/g)].map(([, name]) => name));
  assert.ok(used.size > 50);
  const light = properties(':host');
  const dark = properties(':host([data-theme="dark"])');
  for (const name of used) {
    assert.ok(light[name], `${name} has no light value`);
    assert.ok(dark[name], `${name} has no dark value`);
  }
  // And nothing is set for one theme only.
  assert.deepEqual(Object.keys(dark).filter(name => !light[name]), []);
});

// [foreground, background, minimum ratio, what]: text 4.5:1 (3:1 at 24px, or 18.66px bold); field
// borders, focus outlines and progress fills 3:1 against what is around them (WCAG 1.4.3, 1.4.11).
const pairs = [
  ['--ic-text', '--ic-surface', 4.5, 'card text'],
  ['--ic-text-muted', '--ic-surface', 4.5, 'step and mode line'],
  ['--ic-text-label', '--ic-surface', 4.5, 'section labels'],
  ['--ic-text-body', '--ic-surface', 4.5, 'debrief text'],
  ['--ic-text-deep', '--ic-surface', 4.5, 'time-up notice'],
  ['--ic-text', '--ic-button', 4.5, 'button text'],
  ['--ic-danger', '--ic-button', 4.5, 'Stop'],
  ['--ic-danger', '--ic-surface', 4.5, 'error line'],
  ['--ic-ok', '--ic-surface', 4.5, 'status line'],
  ['#ffffff', '--ic-primary', 4.5, 'primary buttons'],
  ['--ic-focus', '--ic-surface', 3, 'focus outline on the card'],
  ['--ic-focus', '--ic-button', 3, 'focus outline on a button'],
  ['--ic-focus', '--ic-dialog', 3, 'focus outline in a dialog'],
  ['--ic-focus', '--ic-card', 3, 'focus outline on a dialog footer'],
  ['--ic-fill', '--ic-track', 3, 'step progress'],
  ['--ic-text', '--ic-field', 4.5, 'field text'],
  ['--ic-placeholder', '--ic-field', 4.5, 'placeholder'],
  ['--ic-field-border', '--ic-surface', 3, 'field border'],
  ['--ic-field-border', '--ic-field', 3, 'field border inside'],
  ['--ic-info-ink', '--ic-info-bg', 4.5, 'stage eyebrow'],
  ['--ic-text-strong', '--ic-info-bg', 4.5, 'stage headline'],
  ['--ic-text-body', '--ic-info-bg', 4.5, 'stage detail'],
  ['--ic-fill', '--ic-info-track', 3, 'reading countdown'],
  ['--ic-ui-name', '--ic-ui-name-bg', 4.5, 'quoted names'],
  ['--ic-info-ink', '--ic-acting-bg', 4.5, 'acting eyebrow'],
  ['--ic-text-strong', '--ic-acting-bg', 4.5, 'acting headline'],
  ['--ic-acting-fill', '--ic-acting-track', 3, 'acting countdown'],
  ['--ic-result-ink', '--ic-result-bg', 4.5, 'result eyebrow and Why this step'],
  ['--ic-text-deep', '--ic-result-bg', 4.5, 'result detail'],
  ['--ic-text-body', '--ic-result-bg', 4.5, 'reasoning'],
  ['--ic-result-ink', '--ic-success-bg', 4.5, 'success eyebrow'],
  ['--ic-success-headline', '--ic-success-bg', 4.5, 'success headline'],
  ['--ic-checkin-ink', '--ic-checkin-bg', 4.5, 'check-in eyebrow'],
  ['--ic-checkin-headline', '--ic-checkin-bg', 4.5, 'check-in headline'],
  ['#ffffff', '--ic-checkin-button', 4.5, 'check-in primary'],
  ['--ic-recovery-ink', '--ic-recovery-bg', 4.5, 'recovery eyebrow'],
  ['--ic-recovery-headline', '--ic-recovery-bg', 4.5, 'recovery headline'],
  ['--ic-text-body', '--ic-recovery-bg', 4.5, 'recovery detail'],
  ['--ic-recovery-fill', '--ic-recovery-track', 3, 'recovery countdown'],
  ['#ffffff', '--ic-recovery-button', 4.5, 'recovery primary'],
  ['--ic-hint-ink', '--ic-hint-bg', 4.5, 'hint label'],
  ['--ic-hint-text', '--ic-hint-bg', 4.5, 'hint text'],
  ['--ic-hint', '--ic-button', 3, 'hint pips'],
  ['--ic-text', '--ic-dialog', 4.5, 'briefing text'],
  ['--ic-alert-ink', '--ic-dialog', 4.5, 'briefing eyebrow'],
  ['--ic-text-label', '--ic-dialog', 4.5, 'briefing mode'],
  ['--ic-text-deep', '--ic-card', 4.5, 'briefing facts'],
  ['--ic-text-muted', '--ic-card', 4.5, 'briefing countdown'],
  ['--ic-text-title', '--ic-card', 4.5, 'countdown seconds, Keep exploring, step titles'],
  ['--ic-timer-from', '--ic-track', 3, 'briefing timer start'],
  ['--ic-timer-to', '--ic-track', 3, 'briefing timer end'],
  ['#ffffff', '--ic-action', 4.5, 'Begin and Close investigation'],
  ['#ffffff', '--ic-action-hover', 4.5, 'their hover'],
  ['--ic-disabled-text', '--ic-disabled', 4.5, 'Preparing Kibana…'],
  ['--ic-problem-ink', '--ic-problem-bg', 4.5, 'Problem found'],
  ['--ic-text', '--ic-problem-bg', 4.5, 'problem statement'],
  ['--ic-text', '--ic-conclusion-bg', 4.5, 'conclusion'],
  ['#ffffff', '--ic-mark-ok', 4.5, 'right answer mark'],
  ['#ffffff', '--ic-mark-wrong', 4.5, 'wrong answer mark'],
  ['--ic-text-muted', '--ic-unearned', 3, 'score labels beside the bar'],
  ['--ic-text-label', '--ic-quest-bg', 4.5, 'Kibana Quest heading'],
  ['--ic-text-deep', '--ic-quest-bg', 4.5, 'Kibana Quest text'],
];

for (const theme of ['light', 'dark']) {
  test(`the ${theme} theme meets WCAG AA contrast`, () => {
    const failures = pairs.map(([foreground, background, minimum, what]) => {
      const ratio = contrast(resolve(theme, foreground), resolve(theme, background));
      return ratio >= minimum ? null : `${what}: ${foreground} on ${background} is ${ratio.toFixed(2)}:1, under ${minimum}:1`;
    }).filter(Boolean);
    assert.deepEqual(failures, []);
  });

  test(`the ${theme} debrief's tier pills and step chips are readable`, () => {
    const prefix = theme === 'dark' ? ':host([data-theme="dark"]) ' : '';
    const card = themes[theme]['--ic-card'];
    for (const tier of ['dialog.guided-debrief', 'dialog.guided-debrief.tier-steady', 'dialog.guided-debrief.tier-guided']) {
      const {'--tier': fill, '--tier-ink': ink} = properties(tier);
      assert.ok(contrast(ink, fill) >= 4.5, `${tier}: ${ink} on ${fill}`);
    }
    const base = properties(`${prefix}.guided-debrief .gd-step`);
    const outcomes = theme === 'dark'
      ? [':host([data-theme="dark"]) .gd-step.outcome-independent', ':host([data-theme="dark"]) .gd-step.outcome-hinted', ':host([data-theme="dark"]) :is(.gd-step.outcome-shown, .gd-step.outcome-told)']
      : ['.gd-step.outcome-independent', '.gd-step.outcome-hinted', '.gd-step.outcome-shown, .gd-step.outcome-told'];
    for (const tone of [base, ...outcomes.map(properties)]) {
      // A chip's tint is laid over the step's card.
      const chip = `#${rgb(tone['--tone-soft'], card).map(channel => Math.round(channel).toString(16).padStart(2, '0')).join('')}`;
      assert.ok(contrast(tone['--tone-ink'], chip) >= 4.5, `${tone['--tone-ink']} on ${chip}`);
    }
  });
}

test('each ring stands off the page: amber by its dark edge on light Kibana, by itself on dark Kibana', () => {
  const ring = properties(':is(.incident-spotlight,.incident-evidence-highlight)');
  assert.equal(ring['--ring-edge-width'], '2px');
  assert.match(rule(':is(.incident-spotlight,.incident-evidence-highlight)::before'), /box-shadow:0 0 0 var\(--ring-edge-width\) var\(--ring-edge\)/);
  // Borealis's page surfaces (sampled from Kibana 9.5.2), and white dimmed by the spotlight.
  for (const page of ['#ffffff', '#f6f9fc', '#95979b']) assert.ok(contrast(ring['--ring-edge'], page) >= 3, `edge on ${page}`);
  for (const page of ['#07101f', '#0b1628']) {
    assert.ok(contrast(ring['--ring'], page) >= 3, `amber on ${page}`);
    assert.ok(contrast(properties(':host([data-theme="dark"]) .incident-evidence-highlight.primary')['--ring'], page) >= 3, `primary on ${page}`);
  }
  assert.ok(contrast(properties('.incident-evidence-highlight.primary')['--ring'], '#ffffff') >= 3);
});
