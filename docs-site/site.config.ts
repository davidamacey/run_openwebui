/**
 * Single site-identity module.
 *
 * Every project-specific value (name, repo, URLs, nav/footer links, sibling
 * cross-links, landing-page quick start) lives here so this whole docs-site/
 * directory stays a clone of the shared docs framework: a sibling project
 * edits ONLY this file, the data JSONs under `src/data/`, `docs/**`, and
 * `static/img/**`.
 *
 * Nothing here is client-only code (no browser APIs, no JSX) so it can be
 * imported by both `docusaurus.config.ts` (Node.js, build time) and React
 * components (browser, via `@site/site.config`).
 */

export type SiteLink = {label: string; to?: string; href?: string};
export type SiteLinkGroup = {title: string; items: SiteLink[]};

const githubRepo = 'https://github.com/davidamacey/run_openwebui';
const baseUrl = '/run_openwebui/';

// Cross-links to sibling projects that Hearth talks to or shares this docs framework with.
const siblingProjects: SiteLink[] = [
  {label: 'OpenSpeakers', href: 'https://github.com/attevon-llc/OpenSpeakers'},
  {label: 'OpenSpeakers docs', href: 'https://attevon-llc.github.io/OpenSpeakers/'},
  {label: 'OpenTranscribe', href: 'https://github.com/attevon-llc/OpenTranscribe'},
  {label: 'OpenProcessor', href: 'https://github.com/davidamacey/OpenProcessor'},
  {label: 'OpenAudio', href: 'https://github.com/davidamacey/OpenAudio'},
  {label: 'OpenRingDetector', href: 'https://github.com/davidamacey/OpenRingDetector'},
];

export const siteConfig = {
  title: 'Hearth',
  tagline: 'One Open WebUI for the whole household, running on your own server',
  favicon: 'img/favicon.svg',
  logo: 'img/logo.svg',

  // GitHub Pages deployment target.
  organizationName: new URL(githubRepo).pathname.split('/')[1],
  projectName: 'run_openwebui',
  url: 'https://davidamacey.github.io',
  baseUrl,

  githubRepo,
  editUrlBase: `${githubRepo}/tree/main/docs-site/`,

  // The repository has no licence file, so the site claims none.
  footerNote: 'Hearth is part of the run_openwebui repository, which has no licence file yet.',

  heroBadges: ['Self-hosted', 'Home network', 'Built on Open WebUI'],
  heroDemo: null as {src: string; alt: string} | null,

  announcementBar: {
    id: 'fork-not-published',
    content:
      'Hearth uses an Open WebUI image built from our branch, which is <b>not published yet</b>. ' +
      `<a href="${baseUrl}docs/getting-started/install#the-open-webui-image">Read the install notes</a>.`,
    backgroundColor: '#2a1f12',
    textColor: '#f5d9b5',
  },

  // Shown in a screenshot slot until its file exists under static/img/screenshots/.
  screenshotNote: 'Screenshot pending. Use test accounts and sample data only.',
  screenshotCredits: 'Screenshots are taken with test accounts and sample data.',

  // Landing-page quick start (rendered by src/components/QuickStart).
  quickStart: {
    intro:
      'On a Linux server with Docker and an NVIDIA GPU, with the model weights and our Open WebUI ' +
      'branch in place:',
    command:
      `git clone ${githubRepo}.git && cd run_openwebui\n` +
      'scripts/hearth_env_init.sh <server-ip>   # writes .env with random secrets\n' +
      'scripts/hearth.sh build\n' +
      'scripts/hearth.sh up\n' +
      'scripts/hearth.sh configure\n' +
      '# then open http://<server-ip>:8010',
    guideLabel: 'Full install guide, including what you need first',
    guidePath: '/docs/getting-started/install',
  },

  // The "How it works" section's closing link.
  howItWorksMore: {
    prefix: 'See the services, networks and GPUs in the',
    label: 'architecture overview',
    to: '/docs/architecture/overview',
  },

  navbar: {
    title: 'Hearth',
    items: [
      {to: '/docs/getting-started/introduction', position: 'left' as const, label: 'Docs'},
      {to: '/docs/guides/chat-tools', position: 'left' as const, label: 'Chat tools'},
      {to: '/docs/open-webui-modifications', position: 'left' as const, label: 'Open WebUI changes'},
      {to: '/docs/api-reference/gateway', position: 'left' as const, label: 'API'},
      {href: githubRepo, position: 'right' as const, label: 'GitHub'},
    ],
  },

  footerLinkGroups: [
    {
      title: 'Documentation',
      items: [
        {label: 'Getting Started', to: '/docs/getting-started/introduction'},
        {label: 'Configuration', to: '/docs/configuration/basic'},
        {label: 'Architecture', to: '/docs/architecture/overview'},
        {label: 'Troubleshooting', to: '/docs/operations/troubleshooting'},
      ],
    },
    {
      title: 'Project',
      items: [
        {label: 'About and licences', to: '/docs/about'},
        {label: 'GitHub Issues', href: `${githubRepo}/issues`},
        {label: 'GitHub Repository', href: githubRepo},
      ],
    },
    {title: 'Related projects', items: siblingProjects},
  ] satisfies SiteLinkGroup[],
};

export type SiteConfig = typeof siteConfig;
