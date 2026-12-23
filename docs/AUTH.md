# Auth

Password authorization is the default. The password is stored encrypted in a file (`PASSWORD_FILE`). It is at most 72 bytes long, the limit of bcrypt.

On the first start, when password auth is enabled and that file does not exist, the app writes a one-time setup code to the log at warning level. The code is valid for 5 minutes. The setup screen accepts it together with the new password. An expired code is replaced only when the process starts again. A later password change, while signed in, does not use the code.

After 5 failed password logins in a row, further attempts from the same address are rejected for 1 minute. Existing sessions stay valid. The address is the peer of the bundled nginx, so clients behind one external reverse proxy share the limit. The counters are kept in memory and reset on restart.

`OIDC_ENABLED` replaces the password with an OpenID Connect provider.

`OIDC_ALLOWED_EMAILS` and `OIDC_ALLOWED_SUBJECTS` are optional allowlists. An identity is accepted when its email or subject matches either list. Both lists are empty by default, which allows every authenticated identity. An email match counts only when the IdP claim `email_verified` is true. When the IdP does not verify emails, `OIDC_ALLOWED_SUBJECTS` selects the account. Subject matching is exact; email matching is case-insensitive.

Auth cookies are not bound to a domain and are not HTTPS-only until `DOMAIN` and `HTTPS` say otherwise. `DISABLE_AUTH` turns the check off.
