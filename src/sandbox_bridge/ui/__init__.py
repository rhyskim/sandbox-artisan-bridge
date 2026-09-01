"""UI layer: customtkinter widgets.

Rule: modules here must never touch bleak/websockets/asyncio directly.
All interaction with the core layer goes through the thread-safe queue /
concurrent.futures.Future bridge owned by app.py / async_worker.py.
"""
