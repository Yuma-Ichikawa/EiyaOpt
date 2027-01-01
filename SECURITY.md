# Security

Please report security problems privately: open the [Security tab](https://github.com/Yuma-Ichikawa/EiyaOpt/security) of this repository and choose [Report a vulnerability](https://github.com/Yuma-Ichikawa/EiyaOpt/security/advisories/new). Please do not open a public issue for them.

It helps to know the version, how EiyaOpt was started (app, `eiyaopt serve`, MCP, container), and the steps that show the problem.

Fixes are made for the latest release.

## What we consider a security problem

- A model, a document or the answer of an AI that runs code or reads files it should not.
- Access to a server without its token, or to the Studio from another website.
- Secrets, such as the key of an AI service, that appear in results, logs or exports.

How a server is protected, and what you should set up yourself, is described in [Running EiyaOpt as a service](docs/operations.md).
