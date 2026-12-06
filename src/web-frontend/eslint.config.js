export default [{
  files: ['web/static/*.js', 'tests/*.js'],
  languageOptions: {
    ecmaVersion: 2022, sourceType: 'module',
    globals: Object.fromEntries(['document','window','location','fetch','Response','URL','URLSearchParams',
      'AbortController','setTimeout','clearTimeout','performance'].map(name => [name, 'readonly'])),
  },
  rules: { 'no-unused-vars': 'error', 'no-undef': 'error', 'eqeqeq': ['error','always', { null: 'ignore' }] },
}];
