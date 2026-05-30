import asyncio
import json
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse, HTMLResponse
from app.core.redis_client import redis_client
from app.core.logging import logger

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

@router.get("/stream/{store_id}")
async def stream_events(store_id: str, request: Request):
    """Asynchronous generator streaming real-time retail events from Redis Pub/Sub."""
    async def event_generator():
        pubsub = redis_client.pubsub()
        channel = f"store:{store_id}:events"
        await pubsub.subscribe(channel)
        logger.info("sse_dashboard_stream_subscribed", store_id=store_id)
        
        try:
            while True:
                # Terminate stream immediately if client disconnects
                if await request.is_disconnected():
                    logger.info("sse_dashboard_stream_client_disconnected", store_id=store_id)
                    break
                
                # Fetch message with timeout
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg is not None:
                    # yield in SSE format: "data: {JSON}\n\n"
                    yield f"data: {msg['data']}\n\n"
                
                await asyncio.sleep(0.05)
        except Exception as e:
            logger.error("sse_stream_generator_failed", error=str(e))
        finally:
            await pubsub.unsubscribe(channel)
            
    return StreamingResponse(event_generator(), media_type="text/event-stream")

@router.get("", response_class=HTMLResponse)
async def get_dashboard_html():
    """Serves a beautiful, premium real-time React web dashboard served directly from CDN."""
    html_content = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Apex Retail Store Intelligence — Live Dashboard</title>
        <!-- Google Fonts: Inter & Outfit -->
        <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;600;700&family=Outfit:wght@400;600;800&display=swap" rel="stylesheet">
        <!-- Tailwind CSS CDN -->
        <script src="https://cdn.tailwindcss.com"></script>
        <!-- React & Babel CDN for runtime JSX compiling -->
        <script src="https://unpkg.com/react@18/umd/react.production.min.js" crossorigin></script>
        <script src="https://unpkg.com/react-dom@18/umd/react-dom.production.min.js" crossorigin></script>
        <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
        
        <script>
            tailwind.config = {
                theme: {
                    extend: {
                        fontFamily: {
                            sans: ['Inter', 'sans-serif'],
                            heading: ['Outfit', 'sans-serif'],
                        }
                    }
                }
            }
        </script>
        <style>
            body {
                background: linear-gradient(135deg, #0f0c1b 0%, #15102a 50%, #090714 100%);
                color: #f3f4f6;
            }
            .glass {
                background: rgba(255, 255, 255, 0.03);
                backdrop-filter: blur(16px);
                border: 1px rgba(255, 255, 255, 0.06) solid;
                box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
            }
            .glow-purple {
                box-shadow: 0 0 20px rgba(168, 85, 247, 0.4);
            }
            .glow-green {
                box-shadow: 0 0 20px rgba(34, 197, 94, 0.4);
            }
            .glow-red {
                box-shadow: 0 0 20px rgba(239, 68, 68, 0.4);
            }
        </style>
    </head>
    <body class="min-h-screen overflow-x-hidden">
        <div id="root"></div>

        <script type="text/babel">
            const { useState, useEffect, useRef } = React;

            function App() {
                const [storeId, setStoreId] = useState("STORE_BLR_002");
                const [connectionStatus, setConnectionStatus] = useState("DISCONNECTED");
                
                // Real-time Metrics state
                const [uniqueVisitors, setUniqueVisitors] = useState(0);
                const [convertedVisitors, setConvertedVisitors] = useState(0);
                const [queueDepth, setQueueDepth] = useState(0);
                const [joins, setJoins] = useState(0);
                const [abandons, setAbandons] = useState(0);
                
                // Dynamic Heatmap Frequency
                const [zoneFreqs, setZoneFreqs] = useState({
                    "SKINCARE": 0,
                    "BILLING": 0
                });

                // Live event feed
                const [events, setEvents] = useState([]);
                const [anomalies, setAnomalies] = useState([]);

                const eventSourceRef = useRef(null);

                // Fetch initial metrics from REST API
                const fetchInitialState = async () => {
                    try {
                        const mRes = await fetch(`/stores/${storeId}/metrics`);
                        if (mRes.ok) {
                            const mData = await mRes.json();
                            setUniqueVisitors(mData.unique_visitors);
                            setQueueDepth(mData.current_queue_depth);
                            // Set derived conversions
                            setConvertedVisitors(Math.round(mData.unique_visitors * mData.conversion_rate));
                            setAbandons(Math.round(mData.abandonment_rate * 10)); // approximate scale
                            setJoins(10);
                        }

                        const aRes = await fetch(`/stores/${storeId}/anomalies`);
                        if (aRes.ok) {
                            const aData = await aRes.json();
                            setAnomalies(aData.active_anomalies || []);
                        }
                    } catch (e) {
                        console.error("Failed to load initial REST state", e);
                    }
                };

                useEffect(() => {
                    fetchInitialState();

                    // Connect to Server-Sent Events stream
                    setConnectionStatus("CONNECTING");
                    const es = new EventSource(`/dashboard/stream/${storeId}`);
                    eventSourceRef.current = es;

                    es.onopen = () => {
                        setConnectionStatus("CONNECTED");
                        console.log("SSE Stream Connected successfully!");
                    };

                    es.onmessage = (event) => {
                        const evt = JSON.parse(event.data);
                        
                        // Append to live feed
                        setEvents(prev => [evt, ...prev.slice(0, 19)]);
                        
                        // Increment counts based on live event
                        const type = evt.event_type;
                        const isStaff = evt.is_staff;
                        
                        if (!isStaff) {
                            if (type === "ENTRY") {
                                setUniqueVisitors(prev => prev + 1);
                            }
                            else if (type === "ZONE_ENTER") {
                                const zone = evt.zone_id;
                                if (zone) {
                                    setZoneFreqs(prev => ({
                                        ...prev,
                                        [zone]: (prev[zone] || 0) + 1
                                    }));
                                }
                            }
                            else if (type === "BILLING_QUEUE_JOIN") {
                                setQueueDepth(evt.metadata.queue_depth || 0);
                                setJoins(prev => prev + 1);
                            }
                            else if (type === "BILLING_QUEUE_ABANDON") {
                                setQueueDepth(prev => Math.max(0, prev - 1));
                                setAbandons(prev => prev + 1);
                            }
                            else if (type === "ZONE_EXIT" && evt.zone_id === "BILLING") {
                                setQueueDepth(prev => Math.max(0, prev - 1));
                            }
                        }

                        // Check for live correlated purchases (from metadata or logs)
                        if (evt.metadata && evt.metadata.basket_value_inr > 0) {
                            setConvertedVisitors(prev => prev + 1);
                        }
                    };

                    es.onerror = (e) => {
                        setConnectionStatus("DISCONNECTED");
                        console.error("SSE stream disconnected", e);
                    };

                    return () => {
                        es.close();
                    };
                }, [storeId]);

                // Calculate conversions and abandons rates
                const convRate = uniqueVisitors > 0 ? (convertedVisitors / uniqueVisitors) * 100 : 0.0;
                const abandonRate = joins > 0 ? (abandons / joins) * 100 : 0.0;

                return (
                    <div class="container mx-auto p-6 max-w-7xl font-sans">
                        {/* Header Banner */}
                        <header class="flex flex-col md:flex-row justify-between items-center mb-8 pb-6 border-b border-purple-500/10">
                            <div>
                                <h1 class="font-heading font-extrabold text-3xl tracking-tight bg-gradient-to-r from-purple-400 via-pink-400 to-indigo-400 bg-clip-text text-transparent">
                                    APEX STORE INTELLIGENCE
                                </h1>
                                <p class="text-xs text-purple-400/70 font-semibold tracking-wider uppercase mt-1">
                                    Round 2 Production Store Intelligence System
                                </p>
                            </div>
                            
                            {/* Store Selector & Connection indicator */}
                            <div class="flex items-center space-x-4 mt-4 md:mt-0">
                                <select 
                                    value={storeId}
                                    onChange={(e) => setStoreId(e.target.value)}
                                    class="glass text-sm px-4 py-2 rounded-lg border border-purple-500/20 text-purple-300 font-semibold bg-[#110d24] focus:outline-none"
                                >
                                    <option value="STORE_BLR_002">STORE_BLR_002 (Bengaluru)</option>
                                    <option value="STORE_MUM_001">STORE_MUM_001 (Mumbai)</option>
                                </select>
                                
                                <div class={`flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-bold ${
                                    connectionStatus === "CONNECTED" ? "bg-green-500/10 text-green-400 border border-green-500/20 glow-green" :
                                    connectionStatus === "CONNECTING" ? "bg-yellow-500/10 text-yellow-400 border border-yellow-500/20" :
                                    "bg-red-500/10 text-red-400 border border-red-500/20 glow-red"
                                }`}>
                                    <span class={`w-2 h-2 rounded-full ${
                                        connectionStatus === "CONNECTED" ? "bg-green-400 animate-pulse" :
                                        connectionStatus === "CONNECTING" ? "bg-yellow-400 animate-bounce" :
                                        "bg-red-400"
                                    }`}></span>
                                    <span>{connectionStatus}</span>
                                </div>
                            </div>
                        </header>

                        {/* Top Real-time Metrics Grid */}
                        <div class="grid grid-cols-1 md:grid-cols-4 gap-6 mb-8">
                            {/* Card 1: Unique Visitors */}
                            <div class="glass p-6 rounded-2xl relative overflow-hidden">
                                <div class="absolute -right-6 -bottom-6 w-24 h-24 bg-purple-500/5 rounded-full blur-xl"></div>
                                <h3 class="text-xs font-semibold text-purple-300/60 uppercase tracking-widest mb-1">Shoppers Today</h3>
                                <p class="text-4xl font-heading font-extrabold text-white">{uniqueVisitors}</p>
                                <div class="text-xs text-purple-400/50 mt-2">Unique visit sessions (excl. staff)</div>
                            </div>

                            {/* Card 2: Conversion Rate */}
                            <div class="glass p-6 rounded-2xl relative overflow-hidden border-l-2 border-purple-500">
                                <h3 class="text-xs font-semibold text-purple-300/60 uppercase tracking-widest mb-1">Conversion Rate</h3>
                                <p class="text-4xl font-heading font-extrabold text-purple-400">{convRate.toFixed(1)}%</p>
                                <div class="text-xs text-purple-400/50 mt-2">{convertedVisitors} purchased / {uniqueVisitors} total</div>
                            </div>

                            {/* Card 3: Queue Depth */}
                            <div class="glass p-6 rounded-2xl relative overflow-hidden border-l-2 border-yellow-500">
                                <h3 class="text-xs font-semibold text-yellow-300/60 uppercase tracking-widest mb-1">Checkout Queue</h3>
                                <p class="text-4xl font-heading font-extrabold text-yellow-400">{queueDepth}</p>
                                <div class="text-xs text-yellow-400/50 mt-2">Active centroid count inside queue</div>
                            </div>

                            {/* Card 4: Abandonment Rate */}
                            <div class="glass p-6 rounded-2xl relative overflow-hidden border-l-2 border-red-500">
                                <h3 class="text-xs font-semibold text-red-300/60 uppercase tracking-widest mb-1">Queue Abandonment</h3>
                                <p class="text-4xl font-heading font-extrabold text-red-400">{abandonRate.toFixed(1)}%</p>
                                <div class="text-xs text-red-400/50 mt-2">{abandons} abandons / {joins} joins</div>
                            </div>
                        </div>

                        {/* Mid Section: Heatmap zones & Active Anomalies */}
                        <div class="grid grid-cols-1 lg:grid-cols-3 gap-8 mb-8">
                            
                            {/* Live Zone Frequency */}
                            <div class="glass p-6 rounded-2xl lg:col-span-2">
                                <h2 class="font-heading font-bold text-lg text-white mb-4 flex justify-between items-center">
                                    <span>Zone Traffic & Dwells</span>
                                    <span class="text-xs text-purple-400 font-semibold px-2 py-0.5 rounded bg-purple-500/10 uppercase">Live Heatmap</span>
                                </h2>
                                <div class="space-y-4">
                                    <div>
                                        <div class="flex justify-between text-sm mb-1">
                                            <span class="font-medium">Skincare Zone (SKINCARE)</span>
                                            <span class="text-purple-300 font-bold">{zoneFreqs.SKINCARE} entries</span>
                                        </div>
                                        <div class="w-full bg-purple-500/10 h-3 rounded-full overflow-hidden">
                                            <div 
                                                class="bg-gradient-to-r from-purple-500 to-pink-500 h-full rounded-full transition-all duration-500" 
                                                style={{ width: `${Math.min(100, zoneFreqs.SKINCARE * 10)}%` }}
                                            ></div>
                                        </div>
                                    </div>

                                    <div>
                                        <div class="flex justify-between text-sm mb-1">
                                            <span class="font-medium">Checkout Counter (BILLING)</span>
                                            <span class="text-yellow-300 font-bold">{zoneFreqs.BILLING} entries</span>
                                        </div>
                                        <div class="w-full bg-yellow-500/10 h-3 rounded-full overflow-hidden">
                                            <div 
                                                class="bg-gradient-to-r from-yellow-500 to-orange-500 h-full rounded-full transition-all duration-500" 
                                                style={{ width: `${Math.min(100, zoneFreqs.BILLING * 10)}%` }}
                                            ></div>
                                        </div>
                                    </div>
                                </div>
                            </div>

                            {/* Active Anomalies Feed */}
                            <div class="glass p-6 rounded-2xl relative overflow-hidden">
                                <h2 class="font-heading font-bold text-lg text-white mb-4">Active Anomalies</h2>
                                <div class="space-y-4 max-h-[160px] overflow-y-auto">
                                    {anomalies.length === 0 ? (
                                        <div class="text-sm text-purple-400/50 flex flex-col items-center justify-center h-28">
                                            <span class="w-8 h-8 rounded-full bg-green-500/10 flex items-center justify-center text-green-400 border border-green-500/20 mb-2 font-bold">✓</span>
                                            No active anomalies detected
                                        </div>
                                    ) : (
                                        anomalies.map((anom) => (
                                            <div key={anom.anomaly_id} class={`p-3 rounded-xl border text-xs ${
                                                anom.severity === "CRITICAL" ? "bg-red-500/10 border-red-500/20 text-red-300" :
                                                anom.severity === "WARN" ? "bg-yellow-500/10 border-yellow-500/20 text-yellow-300" :
                                                "bg-blue-500/10 border-blue-500/20 text-blue-300"
                                            }`}>
                                                <div class="font-bold uppercase tracking-wider text-[10px] mb-1">{anom.anomaly_type} • {anom.severity}</div>
                                                <p class="mb-1.5">{anom.description}</p>
                                                <div class="text-[10px] font-semibold opacity-80">Action: {anom.suggested_action}</div>
                                            </div>
                                        ))
                                    )}
                                </div>
                            </div>
                        </div>

                        {/* Bottom: Scrolling Live Event Feed */}
                        <div class="glass p-6 rounded-2xl">
                            <h2 class="font-heading font-bold text-lg text-white mb-4">Live Event Telemetry Feed</h2>
                            <div class="overflow-x-auto">
                                <table class="w-full text-left text-xs border-collapse">
                                    <thead>
                                        <tr class="border-b border-purple-500/10 text-purple-300/60 font-semibold uppercase tracking-wider">
                                            <th class="py-2.5">Timestamp</th>
                                            <th>Event Type</th>
                                            <th>Visitor ID</th>
                                            <th>Camera ID</th>
                                            <th>Zone</th>
                                            <th>Staff</th>
                                            <th>Confidence</th>
                                        </tr>
                                    </thead>
                                    <tbody class="divide-y divide-purple-500/5">
                                        {events.length === 0 ? (
                                            <tr>
                                                <td colspan="7" class="py-8 text-center text-purple-400/40">
                                                    Waiting for real-time CCTV events to flow...
                                                </td>
                                            </tr>
                                        ) : (
                                            events.map((evt) => (
                                                <tr key={evt.event_id} class="hover:bg-purple-500/5 transition-colors">
                                                    <td class="py-3 font-mono text-purple-300/80">{evt.timestamp.split("T")[1].replace("Z", "")}</td>
                                                    <td>
                                                        <span class={`px-2 py-0.5 rounded text-[10px] font-bold ${
                                                            evt.event_type === "ENTRY" ? "bg-green-500/10 text-green-400 border border-green-500/20" :
                                                            evt.event_type === "EXIT" ? "bg-red-500/10 text-red-400 border border-red-500/20" :
                                                            "bg-purple-500/10 text-purple-400 border border-purple-500/20"
                                                        }`}>
                                                            {evt.event_type}
                                                        </span>
                                                    </td>
                                                    <td class="font-mono text-white">{evt.visitor_id}</td>
                                                    <td class="font-mono opacity-65">{evt.camera_id}</td>
                                                    <td>{evt.zone_id || "—"}</td>
                                                    <td>{evt.is_staff ? "Yes" : "No"}</td>
                                                    <td class="font-mono opacity-80">{evt.confidence.toFixed(2)}</td>
                                                </tr>
                                            ))
                                        )}
                                    </tbody>
                                </table>
                            </div>
                        </div>
                    </div>
                );
            }

            const root = ReactDOM.createRoot(document.getElementById("root"));
            root.render(<App />);
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=html_content, status_code=200)
