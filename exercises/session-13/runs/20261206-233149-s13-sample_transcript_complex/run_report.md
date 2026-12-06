# Session 13 — estimation graph run

- estimation_id: s13-sample_transcript_complex
- status: validated
- checkpointer: postgres
- duration_ms: 28567

## Requirements
- Develop a backend system for order management, route assignment, shipment tracking, and rate calculation, exposing an API for integration.
- Integrate the backend system with SAP ERP for billing, customer synchronization, and product master management, including IDoc mapping, middleware layer setup, and retry management.
- Create a mobile application for delivery personnel on Android and iOS, allowing them to view daily routes, confirm deliveries with signature and photo, and operate offline with synchronization upon reconnecting.
- Develop an analytics dashboard for management, featuring KPIs for on-time deliveries, costs per route, and incidents, with filtering options by region and customer, and alert notifications for anomalies.

## Components
- Order Management Backend [backend]
- SAP ERP Integration [integration]
- Delivery Personnel Mobile App [mobile]
- Analytics Dashboard [analytics]

## Budget matches
- - Order Management Backend: 38h (ref TASK-2025-0010, distance 0.5374761619688941)
- - Order Management Backend: 21h (ref TASK-2024-0014, distance 0.5393018188804022)
- - Order Management Backend: 30h (ref TASK-2021-0006, distance 0.540115392395419)
- - Order Management Backend: 45h (ref TASK-2024-0014, distance 0.5424718477792534)
- - Order Management Backend: 25h (ref TASK-2022-0002, distance 0.5449987286674829)
- - SAP ERP Integration: 48h (ref TASK-2022-0007, distance 0.4763169783482296)
- - SAP ERP Integration: 30h (ref TASK-2022-0007, distance 0.4881388014380855)
- - SAP ERP Integration: 85h (ref TASK-2023-0013, distance 0.5150757795971592)
- - SAP ERP Integration: 40h (ref TASK-2023-0013, distance 0.5206771011673115)
- - SAP ERP Integration: 22h (ref TASK-2022-0007, distance 0.5360586524935141)
- - Delivery Personnel Mobile App: 28h (ref TASK-2023-0013, distance 0.5350588287750477)
- - Delivery Personnel Mobile App: 23h (ref TASK-2021-0011, distance 0.5460303580545173)
- - Delivery Personnel Mobile App: 52h (ref TASK-2023-0013, distance 0.5547430419987345)
- - Delivery Personnel Mobile App: 48h (ref TASK-2021-0011, distance 0.5620900894975253)
- - Delivery Personnel Mobile App: 22h (ref TASK-2023-0008, distance 0.5675015425981298)
- - Analytics Dashboard: 36h (ref TASK-2023-0008, distance 0.4453164178230914)
- - Analytics Dashboard: 45h (ref TASK-2024-0004, distance 0.45880519157231214)
- - Analytics Dashboard: 41h (ref TASK-2021-0011, distance 0.46897839522644)
- - Analytics Dashboard: 36h (ref TASK-2021-0006, distance 0.46942097146818185)
- - Analytics Dashboard: 37h (ref TASK-2023-0003, distance 0.4709670135342172)

## Estimate
- - Order Management Backend: 30h — The median of the references (38h, 21h, 30h, 45h, 25h) is 30h.
- - SAP ERP Integration: 40h — The median of the references (48h, 30h, 85h, 40h, 22h) is 40h.
- - Delivery Personnel Mobile App: 28h — The median of the references (28h, 23h, 52h, 48h, 22h) is 28h.
- - Analytics Dashboard: 37h — The median of the references (36h, 45h, 41h, 36h, 37h) is 37h.

**Total: 135h (confidence medium)**

## Node trace
- - extract_requirements: 4 requirements
- - classify_components: 4 components
- - search_budgets: 20 matches over 4 components
- - generate_estimate: 4 components, total 135h
- - validate_and_consolidate: validated (0 issues)

## Errors / issues
_(none)_
