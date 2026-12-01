USE agentic_marketing;

CREATE INDEX idx_cust_hold_date_customer_product
    ON dwd_cust_hold_d (data_dt, pty_id, prdt_id);

CREATE UNIQUE INDEX idx_dim_product_prdt_id
    ON dim_product (prdt_id);
