const form = document.querySelector('.annotation-confirm-contents form');
const headings = [...form.querySelectorAll('li')].map(row => ({
  row, title: row.querySelector('[name=title]'), level: row.querySelector('[name=level]'),
  number: row.querySelector('.annotation-confirm-contents-number'),
}));

function updateNumbers() {
  const levels = headings.map(heading => Number(heading.level.value));
  const top = Math.min(...levels);
  const prefixes = headings.map(heading => heading.title.value.match(
    /^\s*([0-9]{1,3}(?:\.[0-9]{1,3}){0,4})\.?\s+\S/,
  ));
  const topPrefixes = prefixes.filter((_, i) => levels[i] === top);
  const sourceNumbering = 2 * topPrefixes.filter(Boolean).length >= topPrefixes.length;
  const stack = [], counts = [0];
  headings.forEach(({row, title, number}, i) => {
    const level = levels[i];
    while (stack.length && stack.at(-1).level >= level) {
      stack.pop();
      counts.pop();
    }
    const position = ++counts[counts.length - 1];
    stack.push({level, position});
    counts.push(0);
    const unnumbered = sourceNumbering && !prefixes[i];
    number.textContent = sourceNumbering ? prefixes[i]?.[1] || '–' : stack.map(item => item.position).join('.');
    row.style.setProperty('--heading-indent', level - top);
    row.toggleAttribute('data-contents-top', level === top);
    if (unnumbered) {
      row.dataset.numberSource = 'none';
      number.setAttribute('aria-hidden', 'true');
      title.removeAttribute('aria-describedby');
    } else {
      delete row.dataset.numberSource;
      number.removeAttribute('aria-hidden');
      title.setAttribute('aria-describedby', number.id);
    }
  });
}

form.addEventListener('change', event => { if (event.target.name === 'level') updateNumbers(); });
form.addEventListener('input', event => { if (event.target.name === 'title') updateNumbers(); });
