import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        ink: "#111827",
        paper: "#f7f7f5",
        accent: "#0f766e",
      },
    },
  },
  plugins: [],
};

export default config;
