/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        forest: '#315C48',
        sage: '#A9BDA5',
        cream: '#F8F5EE',
        terra: '#CB805F',
        ink: '#26352D',
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        display: ['Georgia', 'ui-serif', 'serif'],
      },
      boxShadow: {
        soft: '0 16px 48px rgba(38, 53, 45, .08)',
      },
    },
  },
  plugins: [],
}
