# Export-control self-classification note (E7-1)

**This is a note, not legal advice.** It records how the project reads the public rules on encryption exports,
with the sources it read, so the owner can decide and, if wanted, check with a lawyer or the authorities. Anything
marked *(inferred)* is the author's reading, not a statement in a source. Sources were read on 2026-12-20; the
regulations change (the EAR text below carries amendments to 2024), so re-read them before relying on this.

## 1. What LitePack does with cryptography

From `crates/*/Cargo.toml`, `workers/*/Cargo.toml` and `docs/spec/lpk-v1.md` section 14:

| Use | Primitive | Where |
|---|---|---|
| Archive encryption (the `.lpk` encrypted mode) | AES-256-GCM (suite 1, default) or XChaCha20-Poly1305 (suite 2), both AEAD, 256-bit keys | `crates/lpk-format`, `crates/lpk-check` (`aes-gcm`, `chacha20poly1305`) |
| Password to key | Argon2id (RFC 9106), default t=3, m=64 MiB, p=4 | `argon2` |
| Nonce derivation and keyfile mixing | HKDF-SHA256 | `hkdf`, `sha2` |
| Integrity: frame hashes, Merkle tree, key-slot check | BLAKE3-256 (also keyed, as a MAC-like check) | `blake3` |
| Update-payload verification in the GUI (signature only) | minisign (Ed25519) through the `minisign` crate | `crates/lpk-gui` (E7-7) |
| Update download transport | TLS by Windows' own stack (schannel, through `native-tls`); LitePack ships no TLS library of its own | `tauri-plugin-updater` features in `crates/lpk-gui/Cargo.toml` |
| Reading encrypted foreign archives (ZIP traditional and AES, 7z and others, decrypt only, with a user-given password) | libarchive and the zip reader in `workers/lpk-foreign`; Windows `bcrypt` for random numbers | `crates/lpk-libarchive-sys`, `workers/` |

All of it is standard, published cryptography implemented by open-source libraries; the project designs no
cipher or protocol of its own. Two points to check against the "non-standard cryptography" definition in section 3:
XChaCha20-Poly1305 (the extended-nonce construction is an IETF/IRTF Internet-Draft, not an RFC; plain ChaCha20-Poly1305
is RFC 8439) and BLAKE3 (published, not adopted by a standards body; it is used for integrity, not confidentiality).
The encryption is a feature of an archiver, whose primary function is compression.

## 2. Canada (the publisher is an individual resident in Ontario)

- **Authority.** The Export and Import Permits Act (EIPA) lets the government publish an Export Control List (ECL)
  and requires a permit to export listed goods or technology (EIPA s. 3 and s. 13; *from memory, not fetched*:
  https://laws-lois.justice.gc.ca/eng/acts/E-17/). The ECL is SOR/89-202. Global Affairs Canada publishes
  "A Guide to Canada's Export Control List", which reproduces the list; the Guide says it covers the items listed
  under section 3 of the EIPA (Guide, Introduction). The justice-laws site refused automated access during this
  work (HTTP 403), so the regulation's own text was not read; the Guide was. **Open point: read SOR/89-202
  Schedule 1, Group 1, Category 5 Part 2 on the justice-laws site and compare.**
- **Where cryptography sits.** Group 1 (dual-use), Category 5 Part 2 "Information Security", entry 1-5.A.2.a
  (items designed to use "cryptography for data confidentiality" with a "described security algorithm") and
  1-5.D.2 (the matching software). A symmetric algorithm with a key longer than 56 bits is a described algorithm
  (1-5.A.2.a, Technical Note 2.a), so AES-256 and ChaCha20 are in scope in principle. Authentication, digital
  signature and data integrity are excluded from "cryptography for data confidentiality" (1-5.A.2.a, Technical
  Note 1), so the BLAKE3 hashing and the minisign verification are not what this category is about.
- **Cryptography Note (Note 3 of Category 5 Part 2)** decontrols items that are generally available to the public
  by retail-type sale (over the counter, mail, electronic, telephone), whose cryptographic functionality "cannot easily
  be changed by the user", that are designed for user installation without substantial supplier support, with details
  available to the authority on request. GAC's FAQ on cryptographic items (page dated 2023-02-06,
  https://www.international.gc.ca/controls-controles/export-exportation/crypto/FAQ2011.aspx?lang=eng,
  section B) says the note is informally the Mass Market Note, that all four elements must be met, and that "Source
  code for a cryptographic algorithm does not normally meet Note 3." A compiled installer sold or given out through
  stores plausibly meets it; the source code does not. *(inferred)*
- **General Software Note and "in the public domain"** (Guide, Group 1, General Software Note): the Lists do not
  control "software" that is generally available by retail sale (entry 1), that is "in the public domain" (entry 2),
  or minimum object code (entry 3). The notes under entries 1 and 3 each say the entry "does not release 'software'
  controlled by Category 5 - Part 2"; **entry 2 carries no such note**. The Guide's definition: "in the public
  domain" means software "made available without restrictions upon its further dissemination", and copyright
  restrictions do not remove it from the public domain (Guide, Definitions of Terms Used in Groups 3 and 4, "In the
  public domain"). The General Technology Note has the same release for technology.
- **Reading for LitePack** *(inferred)*: source code published on GitHub under Apache-2.0 OR MIT, and binaries built
  from it and offered without restriction on further dissemination, fit "in the public domain", which the Guide
  does not carve out for Category 5 Part 2. A sale or access restriction (a paid Pro edition, registration walls)
  would take the paid product out of that reading and into Note 3. Note 3 is the fallback for the Store build.
- **Not covered here:** Canada's other measures (the Special Economic Measures Act sanctions, the Area Control List
  of countries, brokering controls) and whether a permit would be needed if the public-domain reading failed.

## 3. United States (the files are hosted on US servers)

Why it applies: GitHub, winget's manifest repository and the Microsoft Store distribute from the US, and the EAR
covers "all items in the United States" (15 CFR 734.3(a)(1)). Microsoft says the same of the Store: "app files can
be stored in the United States", so apps from other countries must comply (section 4 below).
Texts read from the eCFR (versioner API, as of 2026-12-01).

- **Not subject to the EAR when published.** 15 CFR 734.3(b)(3): published software is not subject to the EAR;
  printed encryption source code is not subject, but "encryption source code in electronic form or media" stays
  subject unless the encryption-specific rules say otherwise; publicly available 5D002 encryption object code is
  excluded when its corresponding source code meets § 742.15(b).
  https://www.ecfr.gov/current/title-15/subtitle-B/chapter-VII/subchapter-C/part-734/section-734.3
- **§ 734.7 (published).** (a): software is published, hence not subject to the EAR, when "made available to the
  public without restrictions upon its further dissemination", including posting on public Internet sites
  (734.7(a)(4)). (b): published encryption software classified under ECCN 5D002 "remains subject to the EAR unless"
  it is publicly available object code whose corresponding source code meets § 742.15(b).
  https://www.ecfr.gov/current/title-15/subtitle-B/chapter-VII/subchapter-C/part-734/section-734.7
- **§ 742.15(b) (publicly available encryption source code).** (b)(1): publicly available encryption source code
  classified 5D002 "is not subject to the EAR", even if a fee is charged for products built from it, subject to the
  notification in (b)(2). (b)(2): the notification (email of the URL to BIS and the ENC Encryption Request
  Coordinator) now applies only to source code that provides or performs "non-standard cryptography" as defined in
  part 772. The 2021 rule (86 FR 16482, 29 March 2021, summary: "Eliminates the email notification requirement" for
  publicly available encryption source code "except for" code implementing non-standard cryptography) removed the
  notice for standard cryptography.
  https://www.ecfr.gov/current/title-15/subtitle-B/chapter-VII/subchapter-C/part-742/section-742.15
  https://www.govinfo.gov/content/pkg/FR-2021-03-29/pdf/2021-05481.pdf
- **"Non-standard cryptography"** (§ 772.1): cryptography using "proprietary or unpublished cryptographic
  functionality", including algorithms or protocols "not adopted or approved by a duly recognized international
  standards body" (the text lists IEEE, IETF, ISO, ITU, ETSI, 3GPP, TIA and GSMA as examples) "and have not otherwise
  been published". The two limbs are joined by "and": it takes both non-adoption and non-publication. AES-GCM, Argon2 (RFC 9106), HKDF
  (RFC 5869), SHA-2 and Ed25519 are standardised. XChaCha20-Poly1305 and BLAKE3 are published but, to this author's
  knowledge, not adopted by a standards body *(inferred)*; the definition as worded excludes only things that are
  both non-adopted and unpublished, so both should be outside it, but the owner should confirm this reading because a
  "non-standard" finding would add the (b)(2) email notice.
- **Object code and classification.** Encryption software of this kind is ECCN 5D002 (controlled for encryption,
  "EI" and "NS" reasons) unless the "mass market" Note 3 to Category 5 Part 2 applies, which makes it 5D992 (§ 740.17
  introduction: items meeting Note 3 are classified 5A992 or 5D992 and are "no longer subject to" the "EI" and "NS"
  controls). For software that is public, the route is not needed: publicly available object code whose
  source meets § 742.15(b) is not subject to the EAR (§ 734.7(b), § 734.3(b)(3)). *(inferred:)* a signed installer
  built from the public source and posted without restriction is that object code; a build with extra closed-source
  parts, or one offered under restrictions, is not, and would be self-classified 5D992 (mass market) or 5D002 under
  License Exception ENC § 740.17(b)(1).
- **License Exception ENC § 740.17.** "does not authorize export or reexport to ... any country listed in Country
  Groups E:1 or E:2" (Supplement no. 1 to part 740: the embargoed and terrorist-supporting destinations) nor release
  of source or technology to their nationals. Non-standard cryptography and cryptographic libraries or toolkits
  need a classification request under (b)(3) rather than the self-classification of (b)(1). The 2021 rule removed
  the annual self-classification report for most mass-market products (86 FR 16482).
  https://www.ecfr.gov/current/title-15/subtitle-B/chapter-VII/subchapter-C/part-740/section-740.17
- **Limits that remain.** Not subject to the EAR means no EAR licence is needed, not that anything is permitted:
  US sanctions administered by OFAC (and Canada's) apply separately, and the platforms enforce them (GitHub, the
  Store). *(inferred; OFAC not read for this note.)* The cryptographic libraries LitePack depends on are also
  public, and the "toolkit" language in § 740.17(b)(3)(i) concerns products that provide cryptographic libraries;
  LitePack's libraries are not exposed as a product API *(inferred)*.

## 4. Microsoft Store

Microsoft's page "Export restrictions on cryptography" (last updated 2026-07-15,
https://learn.microsoft.com/windows/uwp/security/export-restrictions-on-cryptography) says all apps in the Store
"must comply" with BIS rules because app files can be stored in the US, even apps uploaded from other countries.
It lists cryptographic uses to consider (digital signatures, "encryption of any data or files that your app uses",
key management, secure channels such as TLS, password encryption, and others) and says an app that uses
cryptography for any task not on its unrestricted list "needs an Export Commodity Classification Number (ECCN)", with
a link to ECCN questions and answers. Its own list is internally tangled (the first list names digital signatures
as a governed use, the second as unrestricted), so it is guidance, not a test.

What the Partner Center submission form itself asks about encryption could not be fetched (the app-properties
pages did not mention it). **Open point: read the live submission form when the Store account exists.**

The answer this note supports *(inferred)*: LitePack uses cryptography (archive encryption, TLS through Windows,
signature checks), so it should answer that it does; the classification is 5D992 (mass market, Note 3: a
retail-style distribution, consumer installation, cryptography not user-modifiable) with the public source, or
not-subject-to-the-EAR for the public build; no licence is required except for the E:1/E:2 destinations;
and the publisher is a Canadian individual. If the form asks for an ECCN, 5D992.c is the candidate; whether the
Store form wants a self-classification report or a BIS classification (CCATS) is for the owner to settle.

## 5. What the owner must confirm or decide

1. Whether to have a lawyer or the Strategic Export Controls Bureau (Global Affairs Canada) confirm the Canadian
   public-domain reading; read SOR/89-202 itself, which this work could not reach.
2. Whether XChaCha20-Poly1305 and BLAKE3 count as "non-standard cryptography" (section 3). If yes, the email notice
   of § 742.15(b)(2) (URL to BIS and NSA) is due; if in doubt it is cheap to send. Alternatively, drop suite 2.
3. That the "without restrictions" premise holds for every public build: no registration wall, no territory
   restriction in the licence, nothing closed in the binary. A paid Pro edition changes section 2 and 3's reading.
4. The Store form's actual encryption question and the ECCN to give (5D992.c is this note's candidate).
5. Whether foreign-format decryption (ZIP and 7z passwords through libarchive and the zip reader) adds anything
   to the classification; this note treats it as the same standard cryptography.
6. Sanctions screening and the platforms' own regional rules (OFAC, Canadian sanctions), which this note did not read.
7. Whether to keep this note as the record, and to re-read the rules before each major release; the dates above
   are those of the sources read on 2026-12-20.
