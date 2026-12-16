import { defineConfig } from 'astro/config';
import mdx from '@astrojs/mdx';

const isGitHubActions = process.env.GITHUB_ACTIONS === 'true';

export default defineConfig({
  site: process.env.SITE_URL ?? 'https://milesradford99.github.io',
  base: process.env.BASE_PATH ?? (isGitHubActions ? '/learn-music' : '/'),
  output: 'static',
  integrations: [mdx()],
});
