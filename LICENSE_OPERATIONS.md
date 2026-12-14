# License Operations

OpenMarquee uses the CyberOly License Hub as the licensing authority. The same
portal can issue licenses for SmartHR, OpenMarquee, and future products.

## Register an installation

1. Open `https://license.cyberoly.com/` and sign in with the vendor password and MFA.
2. Select **Installed Servers** and choose **Pre-Register Server**.
3. Enter the product installation code, product/customer name, contact details,
   plan, status, and expiry date.
4. Save the registration. The installation will appear in the registry and can
   check in from anywhere with internet access.

For OpenMarquee, the installation code is the value shown as **Instance** in
Admin Settings. Use `OpenMarquee` as the customer/product name. New
installations receive a 30-day trial.

## Renew or suspend

Open the matching installation row and use **1 Month**, **3 Months**, **1 Year**,
or **Manage** for a specific expiry date. Use **Suspend** only when access must
be stopped immediately. OpenMarquee checks the portal every five minutes and
updates its state automatically; no local reinstall or manual key replacement
is needed.

## Future products

Register each product with its own installation code and product name. Do not
reuse an installation code between products. The product-aware dashboard and
release channel should be kept separate so a SmartHR license or update can
never be applied to OpenMarquee.

## Recovery and security

- Vendor password recovery is available at
  `https://license.cyberoly.com/auth/forgot-password`.
- Recovery codes are emailed only to the protected vendor address.
- Each recovery OTP expires after 10 minutes and is cleared after one use.
- Microsoft Authenticator MFA, rate limiting, audit logs, signed responses, and
  offline grace limits remain enabled.
