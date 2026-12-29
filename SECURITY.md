# Security

Use [private vulnerability reporting](https://github.com/gregoryhorn/ltg/security/advisories/new) for security issues on `main`. Include the revision, minimal reproduction and likely impact. Do not include live secrets or user data. Coordinate disclosure with the maintainer.

LTG trusts the local launcher and its environment. It is not a multi-tenant sandbox. Use separate OS accounts and state directories for different trust levels. Do not expose stdio over an unauthenticated network bridge. Enable only tools the client may invoke, and treat web, email and file content as untrusted input. External providers can retain requests under their own policies.
