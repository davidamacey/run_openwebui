import type {SidebarsConfig} from '@docusaurus/plugin-content-docs';

const sidebars: SidebarsConfig = {
  docsSidebar: [
    {
      type: 'category',
      label: 'Getting Started',
      collapsed: false,
      items: [
        'getting-started/introduction',
        'getting-started/requirements',
        'getting-started/install',
        'getting-started/first-run',
      ],
    },
    {
      type: 'category',
      label: 'Guides',
      items: [
        'guides/chat-and-models',
        'guides/images-and-video',
        'guides/speech',
        'guides/chat-tools',
        'guides/photos',
        'guides/transcripts',
        'guides/home-camera',
        'guides/web-search',
        'guides/memory',
        'guides/status-alerts',
        'guides/hearth-build',
        'guides/local-coding-agent',
      ],
    },
    'accounts/accounts-and-safety',
    'open-webui-modifications',
    {
      type: 'category',
      label: 'Configuration',
      items: ['configuration/basic', 'configuration/advanced', 'configuration/model-registry'],
    },
    {type: 'category', label: 'API Reference', items: ['api-reference/gateway']},
    'architecture/overview',
    {
      type: 'category',
      label: 'Operations',
      items: ['operations/running', 'operations/troubleshooting'],
    },
    {
      type: 'category',
      label: 'Development',
      items: ['developer-guide/developing', 'developer-guide/releasing'],
    },
    'about',
  ],
};

export default sidebars;
