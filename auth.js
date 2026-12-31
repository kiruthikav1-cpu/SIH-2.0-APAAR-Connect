(() => {
  'use strict';

  const SESSION_KEY = 'sih-demo-auth';
  const DEMO_EMAIL = 'demo@sih.local';
  const DEMO_PASSWORD = 'SIHdemo2026';
  const fileName = window.location.pathname.split('/').pop() || 'index.html';
  const protectedPages = new Set(['index.html', 'students.html', 'validation.html', 'corrections.html']);

  function getSession() {
    try {
      return localStorage.getItem(SESSION_KEY);
    } catch (error) {
      console.error('Demo authentication storage is unavailable:', error);
      return null;
    }
  }

  if (fileName === 'login.html' && getSession()) {
    window.location.replace('index.html');
    return;
  }
  if (protectedPages.has(fileName) && !getSession()) {
    window.location.replace(`login.html?next=${encodeURIComponent(fileName)}`);
    return;
  }

  const form = document.querySelector('#login-form');
  if (form) {
    const errorMessage = document.querySelector('#login-error');
    const emailInput = document.querySelector('#login-email');
    const passwordInput = document.querySelector('#login-password');
    const params = new URLSearchParams(window.location.search);
    const nextPage = params.get('next');
    const allowedNext = protectedPages.has(nextPage) ? nextPage : 'index.html';

    form.addEventListener('submit', (event) => {
      event.preventDefault();
      errorMessage.classList.add('hidden');
      const email = emailInput.value.trim().toLowerCase();
      const password = passwordInput.value;
      if (!email || !password) {
        errorMessage.textContent = 'Enter both your demo email address and password.';
        errorMessage.classList.remove('hidden');
        (!email ? emailInput : passwordInput).focus();
        return;
      }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        errorMessage.textContent = 'Enter a valid email address, such as demo@sih.local.';
        errorMessage.classList.remove('hidden');
        emailInput.focus();
        return;
      }
      if (email !== DEMO_EMAIL || password !== DEMO_PASSWORD) {
        errorMessage.textContent = 'Those credentials do not match the documented demo account. Check the credentials above and try again.';
        errorMessage.classList.remove('hidden');
        passwordInput.focus();
        return;
      }
      try {
        localStorage.setItem(SESSION_KEY, 'demo-session');
        window.location.replace(allowedNext);
      } catch (error) {
        console.error('Unable to start the demo session:', error);
        errorMessage.textContent = 'Demo sign-in could not be saved by this browser. Allow local storage for this page and try again.';
        errorMessage.classList.remove('hidden');
      }
    });
  }

  document.querySelectorAll('[data-logout]').forEach((button) => {
    button.addEventListener('click', () => {
      try {
        localStorage.removeItem(SESSION_KEY);
        window.location.replace('login.html');
      } catch (error) {
        console.error('Unable to end the demo session:', error);
        const message = document.querySelector('#app-error');
        if (message) {
          message.textContent = 'Sign-out could not be completed because browser storage is unavailable. Close this tab to end the local demo session.';
          message.classList.remove('hidden');
        }
      }
    });
  });
})();
