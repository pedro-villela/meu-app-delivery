+-------------------+       1:N       +-------------------+
|       users       |---------------->|    restaurants    |
+-------------------+                 +-------------------+
| id (PK)           |                 | id (PK)           |
| name              |                 | owner_id (FK)     |
| email             |                 | name              |
| password_hash     |                 | latitude          |
| phone             |                 | longitude         |
| role              |                 | delivery_radius_km|
+-------------------+                 | delivery_fee      |
         |                            | logistics_type    |
         | 1:N                        | is_open           |
         |                            +-------------------+
         |                                      |
         v                                      | 1:N
+-------------------+                           v
|      orders       |                 +-------------------+
+-------------------+                 |     products      |
| id (PK)           |                 +-------------------+
| customer_id (FK)  |                 | id (PK)           |
| restaurant_id (FK)|<---+            | restaurant_id (FK)|
| status            |    |            | name              |
| items_total       |    |            | description       |
| delivery_fee      |    |            | price             |
| grand_total       |    |            | is_available      |
| delivery_address  |    |            +-------------------+
| delivery_lat      |    |                      |
| delivery_lng      |    |                      | 1:N
| created_at        |    |                      v
+-------------------+    |            +-------------------+
         |               +------------|    order_items    |
         +--------------------------->+-------------------+
                      1:N             | id (PK)           |
                                      | order_id (FK)     |
                                      | product_id (FK)   |
                                      | quantity          |
                                      | unit_price        |
                                      +-------------------+