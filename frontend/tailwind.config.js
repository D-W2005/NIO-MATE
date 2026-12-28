/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        nio: {
          lime: '#00A6B2',
          bg: '#0B0E11',
          card: '#13181F',
          border: '#1F2937',
        },
      },
    },
  },
  plugins: [],
}
