# qrcode-generator, vendored

`qrcode.mjs` is `dist/qrcode.mjs` from `qrcode-generator@2.0.4` by Kazuhiko Arase,
unmodified. MIT licensed; the licence notice is in the header of the file and the
package declares `"license": "MIT"`.

Why it is here rather than in `package.json`: the only thing this app needs is a
matrix of dark and light modules, rendered as an SVG in the page. Vendoring one
small MIT file keeps that out of the dependency graph, out of the install step
and out of any network path at runtime. It is the same reasoning as the TOTP
implementation on the server: a well-known algorithm, written once, with nothing
to keep up to date behind it.

`qrcode.d.mts` is ours: upstream's type file is for the CommonJS and UMD builds,
and this is the typed surface of the one function the app calls. `QrCode.test.tsx`
decodes the rendered matrix with an independent decoder, so a wrong or unreadable
code fails the suite rather than reaching a person's phone.

To update: take `dist/qrcode.mjs` from the new version, replace the file, and
change the version in the first line above.
