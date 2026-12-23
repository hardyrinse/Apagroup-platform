# Release gates

The platform can run privately with synthetic data. No live publication, real participant enrollment or binding procurement activity is authorized by the development brief.

| Decision or service | Outstanding evidence before live use | Safe path during development |
|---|---|---|
| Corporate and editorial review · D13 | Verify domain, legal entity, contacts, logo, imagery rights and all service claims. Obtain approval for both locales. | Original illustrative artwork, draft copy and no fabricated testimonials, projects or contact details |
| Procurement controls · D14 | Confirm documentary requirements, reviewer mandates, conflict controls, opening and amendment rules, evidence expiry and decision thresholds. Decide whether any case requires separate technical and financial opening. | One assigned team and a single audited opening per RFQ revision. Internal recommendations only |
| Privacy and legal review · D15 | Approve notices and consent wording, controller details, governing jurisdictions, retention, legal holds, access/deletion procedures and cross-border processing. Review licensing for regulated procurement. | Three public policy routes clearly indicate pending approval. Do not ingest real records yet |
| Infrastructure · D16 | Approved host, domain, TLS, private PostgreSQL, secret injection, encrypted and tested off-site backups, logging and alerting. Confirm recovery objectives. | Containers on loopback and disposable databases |
| Communications and malware scanning | Verify SMTP identity and delivery, current ClamAV definitions and socket access, monitoring and quarantine workflow with approved test files. | Local authenticated STARTTLS sink, offline ClamAV with a synthetic signature, quarantine on missing or failed scan |
| Independent acceptance and release | Authorized users validate workflows and translations. Test accessibility, expected traffic and security in the approved environment. Obtain live deployment authorization. | Rehearsal, automated checks and review through develop |

Never attach credentials, production backups, bids or raw participant information to this repository. Configure secrets using the host secret store. The CI build uses synthetic values.
