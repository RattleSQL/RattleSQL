// Runs the binary search from java.util.Arrays with Java's 32-bit arithmetic.
// https://research.google/blog/extra-extra-read-all-about-it-nearly-all-binary-searches-and-mergesorts-are-broken/
(() => {
  const el = id => document.getElementById(id);
  const LIMIT = 2 ** 31 - 1;
  const slider = el('length');
  const presets = [...document.querySelectorAll('[data-length]')];
  const fix = el('fix');
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const text = n => n.toLocaleString('en-US').replace('-', '−');
  const tried = new Map();
  let length = 1000, fixed = false;

  // Look for the last entry, because that pushes both ends of the range up.
  function search(size) {
    const steps = [];
    let low = 0, high = size - 1;
    while (low <= high) {
      const sum = low + high;
      const middle = fixed ? low + Math.trunc((high - low) / 2) : Math.trunc((sum | 0) / 2);
      steps.push({low, high, sum, middle});
      if (middle < 0) return {steps, crashed: true};
      if (middle === size - 1) return {steps, crashed: false};
      low = middle + 1;
    }
    throw new Error('the last entry has to be in the list');
  }

  function render(animate) {
    const {steps, crashed} = search(length);
    const last = steps[steps.length - 1];
    el('list-size').textContent = text(length);
    slider.setAttribute('aria-valuetext', text(length) + ' entries');
    el('why').classList.toggle('crashed', crashed);
    el('why').classList.toggle('fixed', fixed);

    el('ranges').replaceChildren(...steps.map(({low, high, middle}, i) => {
      const row = document.createElement('i');
      const bar = document.createElement('b');
      const dot = document.createElement('u');
      bar.style.left = 100 * low / length + '%';
      bar.style.width = 100 * (high - low + 1) / length + '%';
      dot.style.left = middle < 0 ? '0%' : 100 * (middle + .5) / length + '%';
      if (middle < 0) row.className = 'bad';
      if (animate && !calm) row.style.animationDelay = i * 28 + 'ms';
      else row.style.animation = 'none';
      row.append(bar, dot);
      return row;
    }));

    el('verdict').textContent = crashed ? 'Crash on step ' + steps.length : 'Found in ' + steps.length + ' steps';
    if (crashed) {
      el('sum').textContent = text(last.low) + ' + ' + text(last.high) + ' = ' + text(last.sum);
      el('because').textContent = 'That’s more than ' + text(LIMIT) + ', the biggest number this variable can hold. '
        + 'It wraps around to a negative, and the program goes looking for entry ' + text(last.middle) + '.';
    } else if (fixed) {
      el('sum').textContent = 'low + (high − low) / 2';
      el('because').textContent = 'Measure the gap, halve it, step forward from the low end. '
        + 'The answer never passes the high end, so there is nothing to overflow.';
    } else {
      const most = steps.reduce((most, step) => step.sum > most.sum ? step : most);
      el('sum').textContent = text(most.low) + ' + ' + text(most.high) + ' = ' + text(most.sum);
      el('because').textContent = 'The largest sum in this search. It fits in the variable, so the answer is right.';
    }
    presets.forEach(button => {
      const size = Number(button.dataset.length);
      button.setAttribute('aria-pressed', String(size === length));
      if (size === length) tried.set(size, !crashed);
      if (tried.has(size)) button.dataset.result = tried.get(size) ? 'pass' : 'fail';
      else delete button.dataset.result;
    });
    fix.textContent = fixed ? 'Put the bug back' : 'Use the fixed line';
    el('line').textContent = fixed ? 'middle = low + (high - low) / 2' : 'middle = (low + high) / 2';
    return crashed;
  }

  // The slider runs over powers of ten so ten entries and two billion both fit.
  const scale = Math.log(LIMIT / 10);
  const toLength = value => Math.min(LIMIT, Math.round(10 * Math.exp(scale * value / 1000)));
  const toValue = size => Math.round(1000 * Math.log(size / 10) / scale);
  let broke = false;
  function show(size, animate) {
    length = size;
    const crashed = render(animate);
    if (crashed && !broke) document.dispatchEvent(new CustomEvent('scene-hit', {detail: .9}));
    broke = crashed;
  }
  slider.addEventListener('input', () => show(toLength(Number(slider.value)), false));
  presets.forEach(button => button.addEventListener('click', () => {
    const size = Number(button.dataset.length);
    slider.value = toValue(size);
    show(size, true);
  }));
  fix.addEventListener('click', () => {
    fixed = !fixed;
    tried.clear();
    show(length, true);
  });
  slider.value = toValue(length);
  slider.disabled = fix.disabled = false;
  presets.forEach(button => { button.disabled = false; });
  show(length, true);
})();
