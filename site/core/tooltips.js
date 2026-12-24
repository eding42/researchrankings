// Explanations for column headers and totals marked with data-metric.

import { esc } from './state.js';
import { th } from './localization.js';

export function bindHeaderTooltips(methodologyHref) {
  const tip = document.createElement('div');
  tip.id = 'header-tooltip';
  tip.className = 'header-tooltip';
  tip.setAttribute('role', 'tooltip');
  tip.setAttribute('aria-hidden', 'true');
  document.body.appendChild(tip);

  let currentTarget = null;
  let showTimer = null;
  let hideTimer = null;

  function show(target) {
    clearTimeout(hideTimer);
    if (currentTarget === target && tip.classList.contains('visible')) return;
    currentTarget = target;

    const description = target.getAttribute('title') || target.dataset.originalTitle;
    if (!description) return;

    if (target.hasAttribute('title')) {
      target.dataset.originalTitle = target.getAttribute('title');
      target.removeAttribute('title');
    }

    tip.innerHTML =
      `<div class="header-tooltip-title">${esc((target.firstChild?.textContent || target.textContent).trim())}</div>` +
      `<p class="header-tooltip-desc">${esc(description)}</p>` +
      (target.dataset.metric === 'score' && methodologyHref
        ? `<a href="${methodologyHref}" class="header-tooltip-link">${th('Read methodology →')}</a>` : '');

    tip.style.left = '-9999px';
    tip.style.top = '-9999px';
    tip.classList.add('visible');
    tip.setAttribute('aria-hidden', 'false');

    const rect = target.getBoundingClientRect();
    const tipWidth = tip.offsetWidth;
    const tipHeight = tip.offsetHeight;
    const gap = 6;
    const left = Math.max(12, Math.min(rect.left + rect.width / 2 - tipWidth / 2, window.innerWidth - tipWidth - 12));
    let top = rect.bottom + gap;
    if (top + tipHeight > window.innerHeight - 8 && rect.top - tipHeight - gap > 8) {
      top = rect.top - tipHeight - gap;
    }

    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }

  function hide() {
    clearTimeout(showTimer);
    hideTimer = setTimeout(() => {
      tip.classList.remove('visible');
      tip.setAttribute('aria-hidden', 'true');
      if (currentTarget && currentTarget.dataset.originalTitle) {
        currentTarget.setAttribute('title', currentTarget.dataset.originalTitle);
      }
      currentTarget = null;
    }, 150);
  }

  tip.addEventListener('mouseenter', () => clearTimeout(hideTimer));
  tip.addEventListener('mouseleave', hide);

  const leave = (e) => {
    const target = e.target.closest('[data-metric]');
    if (!target) return;
    clearTimeout(showTimer);
    if (target === currentTarget) hide();
  };
  document.addEventListener('mouseover', (e) => {
    const target = e.target.closest('[data-metric]');
    if (!target) return;
    clearTimeout(hideTimer);
    clearTimeout(showTimer);
    showTimer = setTimeout(() => show(target), 60);
  });
  document.addEventListener('mouseout', leave);
  document.addEventListener('focusin', (e) => {
    const target = e.target.closest('[data-metric]');
    if (target) show(target);
  });
  document.addEventListener('focusout', leave);

  document.addEventListener('click', (e) => {
    const target = e.target.closest('[data-metric]');
    if (!target) {
      if (!e.target.closest('#header-tooltip')) hide();
    } else if (target.closest('button[data-sort]')) {
      // Sort headers are buttons; their click reorders the table instead of
      // pinning a tooltip. Hover and focus still explain the column.
      hide();
    } else {
      e.preventDefault();
      if (currentTarget === target && tip.classList.contains('visible')) hide();
      else show(target);
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') hide();
  });
  window.addEventListener('scroll', () => {
    if (tip.classList.contains('visible')) hide();
  }, { passive: true });
}
