-- erp_inv_gold.dim_item: type-1 current item attributes from each source's latest extract.
-- item_number: JDE IMLITM, Oracle segment1, SAP MATNR without leading zeros. Category through the governed map;
-- franchise code (JDE IMSRP1, Oracle DFF attribute3, SAP MATKL) → label.
INSERT OVERWRITE ${gold}.dim_item
WITH
latest AS (
  SELECT m.source_system, max(m.extract_date) AS extract_date
  FROM ${bronze}.extract_manifest m
  GROUP BY m.source_system
),
franchise AS (
  SELECT * FROM VALUES
    ('KNE', 'Knee'), ('HIP', 'Hip'), ('EXT', 'Extremities'), ('TRA', 'Trauma'), ('SPN', 'Spine'),
    ('INS', 'Instruments'), ('RMT', 'Raw materials'), ('PKG', 'Packaging') AS t(code, label)
),
jde AS (
  SELECT im._source_system AS source_system, CAST(im.IMITM AS STRING) AS source_item_id,
         trim(im.IMLITM) AS item_number, trim(im.IMDSC1) AS item_description,
         'IMGLPT' AS source_category_attribute, trim(im.IMGLPT) AS source_category_value,
         trim(im.IMSRP1) AS franchise_code, trim(im.IMUOM1) AS uom, trim(im.IMLOTS) = '1' AS is_lot_controlled
  FROM ${bronze}.jde_f4101 im
  JOIN latest l ON l.source_system = im._source_system AND l.extract_date = im._extract_date
),
ora AS (
  SELECT sib._source_system AS source_system, CAST(sib.inventory_item_id AS STRING) AS source_item_id,
         min_by(sib.segment1, sib.organization_id) AS item_number,
         min_by(sib.description, sib.organization_id) AS item_description,
         'item_type' AS source_category_attribute, min_by(trim(sib.item_type), sib.organization_id) AS source_category_value,
         min_by(trim(sib.attribute3), sib.organization_id) AS franchise_code,
         min_by(trim(sib.primary_uom_code), sib.organization_id) AS uom,
         max(sib.lot_control_code) = 2 AS is_lot_controlled
  FROM ${bronze}.ora_mtl_system_items_b sib
  JOIN latest l ON l.source_system = sib._source_system AND l.extract_date = sib._extract_date
  GROUP BY sib._source_system, sib.inventory_item_id
),
sap_batch AS (
  SELECT mc._source_system AS source_system, mc.MATNR AS matnr, max(coalesce(trim(mc.XCHPF), '') = 'X') AS batch
  FROM ${bronze}.sap_marc mc
  JOIN latest l ON l.source_system = mc._source_system AND l.extract_date = mc._extract_date
  GROUP BY mc._source_system, mc.MATNR
),
sap AS (
  SELECT ma._source_system AS source_system,
         CASE WHEN ma.MATNR RLIKE '^[0-9]+$' THEN coalesce(nullif(regexp_replace(ma.MATNR, '^0+', ''), ''), '0')
              ELSE trim(ma.MATNR) END AS source_item_id,
         CASE WHEN ma.MATNR RLIKE '^[0-9]+$' THEN coalesce(nullif(regexp_replace(ma.MATNR, '^0+', ''), ''), '0')
              ELSE trim(ma.MATNR) END AS item_number,
         trim(mk.MAKTX) AS item_description, 'MTART' AS source_category_attribute,
         trim(ma.MTART) AS source_category_value, trim(ma.MATKL) AS franchise_code, trim(ma.MEINS) AS uom,
         coalesce(b.batch, false) AS is_lot_controlled
  FROM ${bronze}.sap_mara ma
  JOIN latest l ON l.source_system = ma._source_system AND l.extract_date = ma._extract_date
  LEFT JOIN ${bronze}.sap_makt mk
    ON mk._source_system = ma._source_system AND mk._extract_date = ma._extract_date AND mk.MATNR = ma.MATNR
   AND trim(mk.SPRAS) = 'E'
  LEFT JOIN sap_batch b ON b.source_system = ma._source_system AND b.matnr = ma.MATNR
),
items AS (
  SELECT * FROM jde
  UNION ALL SELECT * FROM ora
  UNION ALL SELECT * FROM sap
)
SELECT
  concat(i.source_system, '|', i.source_item_id) AS item_key,
  i.source_system AS source_system,
  i.source_item_id AS source_item_id,
  i.item_number AS item_number,
  i.item_description AS item_description,
  cm.inventory_category AS inventory_category,
  i.source_category_attribute AS source_category_attribute,
  i.source_category_value AS source_category_value,
  coalesce(fr.label, i.franchise_code) AS franchise,
  i.uom AS uom,
  i.is_lot_controlled AS is_lot_controlled,
  ix.global_item_id AS global_item_id
FROM items i
LEFT JOIN ${gold}.ref_item_category_map cm
  ON cm.source_system = i.source_system AND cm.source_attribute = i.source_category_attribute
 AND cm.source_value = i.source_category_value
LEFT JOIN franchise fr ON fr.code = i.franchise_code
LEFT JOIN ${gold}.ref_item_xref ix ON ix.source_system = i.source_system AND ix.source_item_id = i.source_item_id
