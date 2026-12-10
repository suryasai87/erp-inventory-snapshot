# Shipped snapshot (third read tier)

Empty in a fresh clone. After the setup job has run, export it with
`python scripts/export_snapshot.py -p <profile> --catalog <catalog> --warehouse-id <id>` and redeploy the app.
Until then the app serves from Lakebase and the warehouse; the snapshot tier reports itself unavailable.
