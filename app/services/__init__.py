"""External service clients — Razorpay (now), WAHA (Phase 3).

Services live outside the API layer. API route handlers call services
(e.g. `/api/v1/payments/links` uses `RazorpayClient`). Tools never call
services directly — they go through the API.
"""
