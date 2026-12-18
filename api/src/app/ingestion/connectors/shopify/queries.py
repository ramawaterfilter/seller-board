# ruff: noqa: E501
"""CON-05 read-only operations validated against Shopify Admin 2026-07 (orders / lines
re-validated 2026-12-15 with the Shopify dev schema validator; cost kept under the 1,000
point cap: 10 orders x (10 transactions + 5 refunds x 10 lines))."""

PROBE = """
query RciShopifyProbe { shop { id name myshopifyDomain currencyCode ianaTimezone
billingAddress { countryCodeV2 } } currentAppInstallation { accessScopes { handle } } }
"""

PRODUCTS = """
query RciProducts($after: String) { products(first: 100, after: $after) { nodes { id title
status updatedAt } pageInfo { hasNextPage endCursor } } }
"""

VARIANTS = """
query RciVariants($after: String) { productVariants(first: 100, after: $after) { nodes {
id sku barcode title updatedAt product { id } inventoryItem { id } } pageInfo { hasNextPage
endCursor } } }
"""

INVENTORY = """
query RciInventory($after: String) { inventoryItems(first: 100, after: $after) { nodes {
id sku tracked updatedAt } pageInfo { hasNextPage endCursor } } }
"""

LEVELS = """
query RciInventoryLevels($id: ID!, $after: String) { inventoryItem(id: $id) { id
inventoryLevels(first: 100, after: $after) { nodes { id location { id name }
quantities(names: ["available", "on_hand", "committed"]) { name quantity } } pageInfo {
hasNextPage endCursor } } } }
"""

ORDERS = """
query RciOrders($after: String, $query: String!) { orders(first: 10, after: $after, query: $query,
sortKey: UPDATED_AT) { nodes { id name createdAt updatedAt processedAt cancelledAt displayFinancialStatus
displayFulfillmentStatus currencyCode presentmentCurrencyCode tags customer { id }
totalPriceSet { shopMoney { amount currencyCode } } subtotalPriceSet { shopMoney { amount currencyCode } }
totalTaxSet { shopMoney { amount currencyCode } } currentTotalDiscountsSet { shopMoney { amount currencyCode } }
totalShippingPriceSet { shopMoney { amount currencyCode } } currentTotalPriceSet { shopMoney { amount currencyCode } }
totalRefundedSet { shopMoney { amount currencyCode } } taxLines { title rate priceSet { shopMoney { amount currencyCode } } }
transactions(first: 10) { id kind status gateway processedAt amountSet { shopMoney { amount currencyCode } } }
refunds(first: 5) { id createdAt totalRefundedSet { shopMoney { amount currencyCode } } refundLineItems(first: 10) { nodes {
quantity restockType lineItem { id } subtotalSet { shopMoney { amount currencyCode } }
totalTaxSet { shopMoney { amount currencyCode } } } pageInfo { hasNextPage } } } }
pageInfo { hasNextPage endCursor } } }
"""

LINES = """
query RciOrderLines($id: ID!, $after: String) { order(id: $id) { id lineItems(first: 100, after: $after) {
nodes { id sku quantity variant { id } originalUnitPriceSet { shopMoney { amount currencyCode } }
discountedTotalSet { shopMoney { amount currencyCode } } taxLines { priceSet { shopMoney { amount currencyCode } } } }
pageInfo { hasNextPage endCursor } } } }
"""

# CON-06 Shopify Payments balance transactions (fee per order transaction; DISC-11 verified
# 2026-12-18 against the Admin GraphQL schema: ShopifyPaymentsAccount.balanceTransactions).
BALANCE_TRANSACTIONS = """
query RciBalanceTransactions($after: String, $query: String) { shopifyPaymentsAccount {
balanceTransactions(first: 100, after: $after, query: $query, sortKey: PROCESSED_AT) { nodes {
id type test transactionDate sourceType amount { amount currencyCode } fee { amount currencyCode }
net { amount currencyCode } associatedOrder { id } associatedPayout { id status } }
pageInfo { hasNextPage endCursor } } } }
"""
