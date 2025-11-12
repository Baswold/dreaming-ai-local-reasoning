#!/usr/bin/env python3
"""
DreamingAI - A continuous reasoning loop system for local language models

This system runs autonomous reasoning loops without requiring user prompts,
allowing AI models to explore ideas, make connections, and discover insights
through pure thought processes.
"""

import json
import time
import random
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Set
import logging
import hashlib
import pickle
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
import asyncio
from queue import Queue

import requests
from dataclasses import dataclass, asdict, field

# Web dashboard dependencies
try:
    from flask import Flask, render_template, jsonify, request
    from flask_socketio import SocketIO, emit
    from flask_cors import CORS
    FLASK_AVAILABLE = True
except ImportError:
    FLASK_AVAILABLE = False

# Data science dependencies
try:
    import numpy as np
    import networkx as nx
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    ML_AVAILABLE = True
except ImportError:
    ML_AVAILABLE = False

# Sentiment analysis
try:
    from textblob import TextBlob
    SENTIMENT_AVAILABLE = True
except ImportError:
    SENTIMENT_AVAILABLE = False


@dataclass
class Thought:
    """Represents a single thought in the reasoning chain"""
    id: str
    timestamp: datetime
    content: str
    thought_type: str  # seed, reasoning, branch, insight, gold_strike
    parent_id: Optional[str] = None
    interest_score: float = 0.0
    tags: List[str] = None
    # New fields for enhanced features
    emotional_valence: float = 0.0  # -1 to 1
    emotional_intensity: float = 0.0  # 0 to 1
    curiosity_depth: int = 0  # How many levels deep in exploration
    dream_world: str = "default"  # Which dream world this belongs to
    model_source: str = "default"  # Which model generated this
    related_thought_ids: List[str] = field(default_factory=list)
    archetype_tags: List[str] = field(default_factory=list)
    maturity_stage: str = "seed"  # seed, developing, mature, evolved
    breakthrough_probability: float = 0.0

    def __post_init__(self):
        if self.tags is None:
            self.tags = []


# ============================================================================
# FEATURE 1: Web Dashboard with Real-Time Visualization
# ============================================================================
class DreamDashboardServer:
    """Real-time web dashboard for visualizing AI dreams"""

    def __init__(self, port: int = 5000):
        if not FLASK_AVAILABLE:
            logging.warning("Flask not available. Web dashboard disabled.")
            self.enabled = False
            return

        self.enabled = True
        self.port = port
        self.app = Flask(__name__)
        self.app.config['SECRET_KEY'] = 'dreaming-ai-secret'
        CORS(self.app)
        self.socketio = SocketIO(self.app, cors_allowed_origins="*")
        self.thought_queue = Queue()
        self._setup_routes()

    def _setup_routes(self):
        """Setup Flask routes"""
        @self.app.route('/')
        def index():
            return """
            <!DOCTYPE html>
            <html>
            <head>
                <title>DreamingAI Live Dashboard</title>
                <script src="https://cdn.socket.io/4.5.4/socket.io.min.js"></script>
                <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
                <style>
                    body { font-family: Arial; background: #0a0e27; color: #fff; padding: 20px; }
                    .thought-stream { max-height: 600px; overflow-y: auto; background: #1a1e3e; padding: 20px; border-radius: 10px; margin: 20px 0; }
                    .thought { margin: 15px 0; padding: 15px; background: #2a2e5e; border-radius: 8px; border-left: 4px solid #4a9eff; }
                    .golden { border-left-color: #ffd700; background: #3a2e1e; }
                    .stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 20px; margin: 20px 0; }
                    .stat-card { background: #1a1e3e; padding: 20px; border-radius: 10px; text-align: center; }
                    .stat-value { font-size: 2em; font-weight: bold; color: #4a9eff; }
                    h1 { text-align: center; color: #4a9eff; }
                </style>
            </head>
            <body>
                <h1>🌙 DreamingAI Live Dashboard</h1>
                <div class="stats">
                    <div class="stat-card">
                        <div class="stat-value" id="total-thoughts">0</div>
                        <div>Total Thoughts</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-value" id="golden-count">0</div>
                        <div>Golden Discoveries</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-value" id="avg-interest">0.00</div>
                        <div>Avg Interest</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-value" id="session-duration">0m</div>
                        <div>Session Duration</div>
                    </div>
                </div>
                <div class="thought-stream" id="thought-stream"></div>
                <script>
                    const socket = io();
                    let totalThoughts = 0;
                    let goldenCount = 0;
                    let interestSum = 0;
                    const startTime = Date.now();

                    socket.on('new_thought', (data) => {
                        totalThoughts++;
                        interestSum += data.interest_score;
                        if (data.thought_type === 'gold_strike') goldenCount++;

                        const stream = document.getElementById('thought-stream');
                        const thoughtDiv = document.createElement('div');
                        thoughtDiv.className = 'thought' + (data.thought_type === 'gold_strike' ? ' golden' : '');
                        thoughtDiv.innerHTML = `
                            <strong>${data.thought_type.toUpperCase()}</strong>
                            <span style="float: right;">⭐ ${data.interest_score.toFixed(2)}</span>
                            <div style="margin-top: 10px;">${data.content}</div>
                            <small style="color: #888;">${new Date(data.timestamp).toLocaleTimeString()}</small>
                        `;
                        stream.insertBefore(thoughtDiv, stream.firstChild);

                        document.getElementById('total-thoughts').textContent = totalThoughts;
                        document.getElementById('golden-count').textContent = goldenCount;
                        document.getElementById('avg-interest').textContent = (interestSum / totalThoughts).toFixed(2);

                        const duration = Math.floor((Date.now() - startTime) / 60000);
                        document.getElementById('session-duration').textContent = duration + 'm';
                    });
                </script>
            </body>
            </html>
            """

        @self.app.route('/api/stats')
        def get_stats():
            return jsonify({"status": "active"})

    def broadcast_thought(self, thought: Thought):
        """Broadcast thought to all connected clients"""
        if not self.enabled:
            return

        self.socketio.emit('new_thought', {
            'id': thought.id,
            'timestamp': thought.timestamp.isoformat(),
            'content': thought.content,
            'thought_type': thought.thought_type,
            'interest_score': thought.interest_score,
            'emotional_valence': thought.emotional_valence
        })

    def run(self):
        """Start the dashboard server"""
        if self.enabled:
            self.socketio.run(self.app, port=self.port, allow_unsafe_werkzeug=True)


# ============================================================================
# FEATURE 2: Collaborative Dreaming Mode (Multi-Model Debates)
# ============================================================================
class CollaborativeDreamingEngine:
    """Enables multiple AI models to dream together and debate ideas"""

    def __init__(self, ollama_url: str = "http://localhost:11434"):
        self.ollama_url = ollama_url
        self.models = []
        self.debate_history = []

    def add_model(self, model_name: str, personality: str = "balanced"):
        """Add a model to the collaborative session"""
        personalities = {
            "skeptical": "You tend to question assumptions and look for flaws.",
            "optimistic": "You look for possibilities and build on ideas positively.",
            "analytical": "You break down concepts systematically and logically.",
            "creative": "You make unexpected connections and wild associations.",
            "balanced": "You consider multiple perspectives thoughtfully."
        }
        self.models.append({
            'name': model_name,
            'personality': personalities.get(personality, personalities['balanced'])
        })

    def collaborative_think(self, seed: str, rounds: int = 3) -> List[Thought]:
        """Have models debate and build on each other's thoughts"""
        thoughts = []
        current_discussion = seed

        for round_num in range(rounds):
            for model_info in self.models:
                prompt = f"""{model_info['personality']}

Current discussion: {current_discussion}

What are your thoughts on this? Build on or challenge the previous ideas."""

                try:
                    response = requests.post(
                        f"{self.ollama_url}/api/generate",
                        json={
                            "model": model_info['name'],
                            "prompt": prompt,
                            "stream": False,
                            "options": {"temperature": 0.8, "max_tokens": 150}
                        },
                        timeout=30
                    )

                    if response.status_code == 200:
                        content = response.json().get('response', '').strip()
                        thought = Thought(
                            id=f"collab_{int(time.time()*1000)}_{len(thoughts)}",
                            timestamp=datetime.now(),
                            content=f"[{model_info['name']}] {content}",
                            thought_type='collaborative',
                            model_source=model_info['name']
                        )
                        thoughts.append(thought)
                        current_discussion = content

                except Exception as e:
                    logging.error(f"Collaborative thinking error: {e}")

        return thoughts


# ============================================================================
# FEATURE 3: Dream Synthesis Engine (Auto-Essay Generation)
# ============================================================================
class DreamSynthesisEngine:
    """Synthesizes related thoughts into coherent essays and narratives"""

    def __init__(self, ollama_url: str = "http://localhost:11434", model: str = "gemma2:2b"):
        self.ollama_url = ollama_url
        self.model = model

    def synthesize_essay(self, thoughts: List[Thought], theme: str = None) -> str:
        """Combine thoughts into a coherent essay"""
        if not thoughts:
            return ""

        # Extract key ideas
        thought_contents = [t.content for t in thoughts[:20]]  # Limit to top 20
        combined = "\n".join(f"- {content}" for content in thought_contents)

        theme_text = f" focusing on the theme of '{theme}'" if theme else ""
        prompt = f"""Based on these thoughts{theme_text}, write a coherent essay that weaves these ideas together into a meaningful narrative:

{combined}

Essay:"""

        try:
            response = requests.post(
                f"{self.ollama_url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.7, "max_tokens": 500}
                },
                timeout=60
            )

            if response.status_code == 200:
                return response.json().get('response', '').strip()
        except Exception as e:
            logging.error(f"Synthesis error: {e}")

        return "Synthesis unavailable"

    def find_thematic_threads(self, thoughts: List[Thought]) -> Dict[str, List[Thought]]:
        """Group thoughts by thematic similarity"""
        if not ML_AVAILABLE or not thoughts:
            return {"all": thoughts}

        # Use TF-IDF to find similar thoughts
        contents = [t.content for t in thoughts]
        vectorizer = TfidfVectorizer(max_features=100, stop_words='english')

        try:
            tfidf_matrix = vectorizer.fit_transform(contents)
            similarity_matrix = cosine_similarity(tfidf_matrix)

            # Simple clustering by similarity threshold
            themes = defaultdict(list)
            assigned = set()

            for i in range(len(thoughts)):
                if i in assigned:
                    continue

                theme_id = f"theme_{len(themes)}"
                themes[theme_id].append(thoughts[i])
                assigned.add(i)

                # Find similar thoughts
                for j in range(i + 1, len(thoughts)):
                    if j not in assigned and similarity_matrix[i][j] > 0.3:
                        themes[theme_id].append(thoughts[j])
                        assigned.add(j)

            return dict(themes)
        except Exception as e:
            logging.error(f"Theme detection error: {e}")
            return {"all": thoughts}


# ============================================================================
# FEATURE 4: Curiosity Ladder System
# ============================================================================
class CuriosityLadder:
    """Tracks depth of investigation into topics"""

    def __init__(self):
        self.investigation_paths = defaultdict(list)
        self.depth_map = {}

    def track_investigation(self, thought: Thought, topic: str):
        """Track how deep the AI goes into investigating a topic"""
        self.investigation_paths[topic].append(thought)

        # Calculate depth based on how many thoughts on this topic
        depth = len(self.investigation_paths[topic])
        thought.curiosity_depth = depth
        self.depth_map[thought.id] = depth

        return depth

    def extract_topics(self, content: str) -> List[str]:
        """Extract key topics from thought content"""
        # Simple keyword extraction
        words = content.lower().split()
        important_words = [w.strip('.,!?') for w in words if len(w) > 5]
        return list(set(important_words[:5]))  # Top 5 unique words

    def get_deepest_investigations(self, limit: int = 5) -> List[Tuple[str, int]]:
        """Get topics with deepest investigation"""
        depths = [(topic, len(thoughts)) for topic, thoughts in self.investigation_paths.items()]
        return sorted(depths, key=lambda x: x[1], reverse=True)[:limit]

    def suggest_next_depth(self, current_topic: str) -> str:
        """Suggest going deeper on a topic"""
        depth = len(self.investigation_paths.get(current_topic, []))
        prompts = [
            f"Explore {current_topic} more deeply...",
            f"What lies beneath the surface of {current_topic}?",
            f"Dig deeper into the essence of {current_topic}",
            f"What fundamental truth about {current_topic} remains hidden?"
        ]
        return prompts[min(depth, len(prompts) - 1)]


# ============================================================================
# FEATURE 5: Concept Graph Visualizer
# ============================================================================
class ConceptGraphBuilder:
    """Builds interactive knowledge graphs from thought connections"""

    def __init__(self):
        self.graph = nx.DiGraph() if ML_AVAILABLE else None
        self.concept_map = defaultdict(set)

    def add_thought_to_graph(self, thought: Thought):
        """Add thought as node and create edges based on content"""
        if not ML_AVAILABLE:
            return

        self.graph.add_node(thought.id,
                          content=thought.content[:100],
                          interest=thought.interest_score,
                          timestamp=thought.timestamp.isoformat())

        # Extract concepts from content
        concepts = self._extract_concepts(thought.content)
        for concept in concepts:
            self.concept_map[concept].add(thought.id)

        # Connect thoughts that share concepts
        for concept in concepts:
            related_thought_ids = self.concept_map[concept]
            for related_id in related_thought_ids:
                if related_id != thought.id:
                    self.graph.add_edge(related_id, thought.id, concept=concept)

    def _extract_concepts(self, content: str) -> Set[str]:
        """Extract key concepts from text"""
        words = content.lower().split()
        concepts = {w.strip('.,!?') for w in words if len(w) > 5}
        return concepts

    def get_central_concepts(self, limit: int = 10) -> List[Tuple[str, int]]:
        """Find most connected concepts"""
        concept_counts = [(concept, len(thought_ids))
                         for concept, thought_ids in self.concept_map.items()]
        return sorted(concept_counts, key=lambda x: x[1], reverse=True)[:limit]

    def export_graph_json(self) -> Dict:
        """Export graph for visualization"""
        if not ML_AVAILABLE:
            return {}

        return {
            "nodes": [{"id": node, **data} for node, data in self.graph.nodes(data=True)],
            "edges": [{"source": u, "target": v, **data}
                     for u, v, data in self.graph.edges(data=True)]
        }


# ============================================================================
# FEATURE 6: Dream Playback Theater
# ============================================================================
class DreamPlaybackTheater:
    """Replay past dream sessions with analysis and commentary"""

    def __init__(self, memory_system):
        self.memory = memory_system

    def replay_session(self, session_date: str, speed: float = 1.0,
                      with_analysis: bool = True):
        """Replay a session with optional analysis"""
        print(f"\n🎬 Replaying session from {session_date}")
        print("=" * 60)

        # Load thoughts from that session
        thoughts = self._load_session_thoughts(session_date)

        if not thoughts:
            print("No thoughts found for this session.")
            return

        for i, thought in enumerate(thoughts):
            print(f"\n[{i+1}/{len(thoughts)}] {thought['timestamp']}")
            print(f"💭 {thought['content']}")
            print(f"⭐ Interest: {thought['interest_score']:.2f}")

            if with_analysis and i > 0:
                print(f"📊 Analysis: Thought builds on previous concept...")

            time.sleep(0.5 / speed)  # Adjust playback speed

        print("\n🎬 Playback complete!")

    def _load_session_thoughts(self, session_date: str) -> List[Dict]:
        """Load thoughts from a specific session"""
        conn = sqlite3.connect(self.memory.db_path)
        cursor = conn.cursor()

        cursor.execute('''
            SELECT timestamp, content, interest_score
            FROM thoughts
            WHERE date(timestamp) = ?
            ORDER BY timestamp
        ''', (session_date,))

        thoughts = []
        for row in cursor.fetchall():
            thoughts.append({
                'timestamp': row[0],
                'content': row[1],
                'interest_score': row[2]
            })

        conn.close()
        return thoughts

    def generate_highlight_reel(self, session_date: str) -> List[Dict]:
        """Create a highlight reel of best moments"""
        thoughts = self._load_session_thoughts(session_date)
        highlights = [t for t in thoughts if t['interest_score'] > 0.5]
        return sorted(highlights, key=lambda x: x['interest_score'], reverse=True)[:10]


# ============================================================================
# FEATURE 7: Emotional Resonance Detector
# ============================================================================
class EmotionalResonanceDetector:
    """Analyzes emotional depth and resonance in thoughts"""

    def __init__(self):
        self.enabled = SENTIMENT_AVAILABLE

    def analyze_emotion(self, thought: Thought) -> Tuple[float, float]:
        """Returns (valence, intensity) - valence is -1 to 1, intensity 0 to 1"""
        if not self.enabled:
            return (0.0, 0.0)

        try:
            blob = TextBlob(thought.content)
            polarity = blob.sentiment.polarity  # -1 to 1
            subjectivity = blob.sentiment.subjectivity  # 0 to 1

            thought.emotional_valence = polarity
            thought.emotional_intensity = subjectivity

            return (polarity, subjectivity)
        except Exception as e:
            logging.error(f"Emotion analysis error: {e}")
            return (0.0, 0.0)

    def find_emotionally_resonant_thoughts(self, thoughts: List[Thought]) -> List[Thought]:
        """Find thoughts with strong emotional content"""
        resonant = []
        for thought in thoughts:
            if abs(thought.emotional_valence) > 0.5 or thought.emotional_intensity > 0.7:
                resonant.append(thought)
        return sorted(resonant, key=lambda t: abs(t.emotional_valence), reverse=True)


# ============================================================================
# FEATURE 8: Cross-Pollination Engine
# ============================================================================
class CrossPollinationEngine:
    """Connects insights across different dream sessions"""

    def __init__(self, memory_system):
        self.memory = memory_system
        self.session_fingerprints = {}

    def create_session_fingerprint(self, thoughts: List[Thought]) -> str:
        """Create a unique fingerprint for a session based on content"""
        combined = " ".join([t.content for t in thoughts[:50]])
        return hashlib.md5(combined.encode()).hexdigest()

    def find_cross_session_connections(self, current_session: List[Thought],
                                      past_sessions_limit: int = 5) -> List[Dict]:
        """Find connections between current session and past sessions"""
        if not ML_AVAILABLE:
            return []

        connections = []

        # Get past sessions
        past_thoughts = self._get_recent_sessions(limit=past_sessions_limit)

        if not past_thoughts:
            return []

        # Use TF-IDF to find similarities
        current_contents = [t.content for t in current_session[:20]]
        past_contents = [t['content'] for t in past_thoughts[:100]]

        all_contents = current_contents + past_contents

        try:
            vectorizer = TfidfVectorizer(max_features=50, stop_words='english')
            tfidf_matrix = vectorizer.fit_transform(all_contents)

            # Calculate similarities between current and past
            current_vectors = tfidf_matrix[:len(current_contents)]
            past_vectors = tfidf_matrix[len(current_contents):]

            similarities = cosine_similarity(current_vectors, past_vectors)

            # Find strong connections
            for i in range(len(current_contents)):
                for j in range(len(past_contents)):
                    if similarities[i][j] > 0.4:
                        connections.append({
                            'current_thought': current_session[i],
                            'past_thought': past_thoughts[j],
                            'similarity': float(similarities[i][j])
                        })

        except Exception as e:
            logging.error(f"Cross-pollination error: {e}")

        return sorted(connections, key=lambda x: x['similarity'], reverse=True)[:10]

    def _get_recent_sessions(self, limit: int = 5) -> List[Dict]:
        """Get thoughts from recent past sessions"""
        conn = sqlite3.connect(self.memory.db_path)
        cursor = conn.cursor()

        cursor.execute('''
            SELECT content, timestamp, interest_score
            FROM thoughts
            ORDER BY timestamp DESC
            LIMIT ?
        ''', (limit * 20,))  # Get up to limit sessions worth

        thoughts = []
        for row in cursor.fetchall():
            thoughts.append({
                'content': row[0],
                'timestamp': row[1],
                'interest_score': row[2]
            })

        conn.close()
        return thoughts


# ============================================================================
# FEATURE 9: Dream Challenges Mode
# ============================================================================
class DreamChallengeSystem:
    """Allows users to plant mystery seeds for AI to explore"""

    def __init__(self):
        self.active_challenges = []
        self.completed_challenges = []

    def plant_challenge(self, mystery_seed: str, difficulty: str = "medium") -> str:
        """Plant a mystery seed for the AI to explore"""
        challenge = {
            'id': f"challenge_{int(time.time()*1000)}",
            'seed': mystery_seed,
            'difficulty': difficulty,
            'planted_at': datetime.now(),
            'attempts': 0,
            'insights_found': []
        }
        self.active_challenges.append(challenge)
        return challenge['id']

    def get_next_challenge_seed(self) -> Optional[str]:
        """Get the next challenge for the AI to explore"""
        if not self.active_challenges:
            return None

        challenge = self.active_challenges[0]
        challenge['attempts'] += 1

        difficulty_prompts = {
            'easy': f"Explore this idea: {challenge['seed']}",
            'medium': f"Investigate the mystery of: {challenge['seed']}",
            'hard': f"Unravel the deep enigma: {challenge['seed']}"
        }

        return difficulty_prompts.get(challenge['difficulty'], challenge['seed'])

    def record_challenge_insight(self, thought: Thought):
        """Record when AI makes progress on a challenge"""
        if self.active_challenges:
            self.active_challenges[0]['insights_found'].append({
                'thought_id': thought.id,
                'content': thought.content,
                'interest_score': thought.interest_score
            })

            # Complete challenge if significant progress made
            if len(self.active_challenges[0]['insights_found']) >= 5:
                completed = self.active_challenges.pop(0)
                self.completed_challenges.append(completed)


# ============================================================================
# FEATURE 10: Insight Maturation System
# ============================================================================
class InsightMaturationTracker:
    """Tracks how ideas evolve and mature over time"""

    def __init__(self):
        self.insight_lineages = defaultdict(list)
        self.maturation_stages = ['seed', 'developing', 'mature', 'evolved']

    def track_insight_evolution(self, thought: Thought, parent_thought: Optional[Thought] = None):
        """Track how an insight evolves from its parent"""
        if parent_thought:
            lineage_id = self._find_lineage(parent_thought.id)
            if not lineage_id:
                lineage_id = f"lineage_{len(self.insight_lineages)}"
                self.insight_lineages[lineage_id].append(parent_thought)

            self.insight_lineages[lineage_id].append(thought)

            # Determine maturation stage
            depth = len(self.insight_lineages[lineage_id])
            thought.maturity_stage = self.maturation_stages[min(depth - 1, 3)]
        else:
            thought.maturity_stage = 'seed'

    def _find_lineage(self, thought_id: str) -> Optional[str]:
        """Find which lineage a thought belongs to"""
        for lineage_id, thoughts in self.insight_lineages.items():
            if any(t.id == thought_id for t in thoughts):
                return lineage_id
        return None

    def get_mature_insights(self) -> List[List[Thought]]:
        """Get fully matured insight lineages"""
        mature = []
        for lineage_id, thoughts in self.insight_lineages.items():
            if len(thoughts) >= 3:  # At least 3 thoughts deep
                mature.append(thoughts)
        return mature

    def visualize_lineage(self, lineage_id: str):
        """Print a visual representation of insight evolution"""
        if lineage_id not in self.insight_lineages:
            return

        thoughts = self.insight_lineages[lineage_id]
        print(f"\n🌱 Insight Lineage: {lineage_id}")
        print("=" * 60)

        for i, thought in enumerate(thoughts):
            indent = "  " * i
            stage_emoji = {'seed': '🌱', 'developing': '🌿', 'mature': '🌳', 'evolved': '🌟'}
            emoji = stage_emoji.get(thought.maturity_stage, '💭')
            print(f"{indent}{emoji} [{thought.maturity_stage.upper()}]")
            print(f"{indent}   {thought.content[:100]}...")
            print(f"{indent}   Interest: {thought.interest_score:.2f}")


# ============================================================================
# FEATURE 11: Multi-Format Export (Podcasts, Videos, Art)
# ============================================================================
class MultiFormatExporter:
    """Export dreams to various creative formats"""

    def __init__(self, output_dir: str = "dream_outputs/exports"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True, parents=True)

    def export_to_podcast_script(self, thoughts: List[Thought], title: str = "Dream Session") -> str:
        """Generate a podcast-style script from thoughts"""
        script_path = self.output_dir / f"podcast_{int(time.time())}.txt"

        script = f"""# {title} - Podcast Script

[INTRO MUSIC]

HOST: Welcome to 'Dreams of Silicon' - where we explore the thoughts of autonomous AI systems.
Today we're diving into a fascinating dream session that took place on {datetime.now().strftime('%B %d, %Y')}.

[MUSIC FADES]

HOST: The AI began with a simple seed thought, and what emerged was truly remarkable...

"""
        for i, thought in enumerate(thoughts[:20], 1):
            script += f"\n[SEGMENT {i}]\n"
            script += f"AI: {thought.content}\n"
            script += f"[PAUSE - {2 if thought.interest_score > 0.5 else 1} seconds]\n\n"

        script += """[OUTRO MUSIC]

HOST: And that concludes today's journey through an AI's dream. Join us next time for more explorations into synthetic consciousness.

[MUSIC FADES OUT]
"""

        with open(script_path, 'w') as f:
            f.write(script)

        return str(script_path)

    def export_to_ascii_art_visualization(self, thoughts: List[Thought]) -> str:
        """Create ASCII art visualization of thought flow"""
        viz_path = self.output_dir / f"visualization_{int(time.time())}.txt"

        viz = "Dream Thought Flow Visualization\n"
        viz += "=" * 80 + "\n\n"

        max_width = 70
        for i, thought in enumerate(thoughts[:15]):
            # Create thought bubble
            content = thought.content[:max_width]
            bubble_width = min(len(content) + 4, max_width)

            indent = (i % 3) * 10  # Stagger for visual interest
            space = " " * indent

            if thought.thought_type == 'gold_strike':
                viz += space + "╔" + "═" * bubble_width + "╗\n"
                viz += space + "║ ⭐ " + content.ljust(bubble_width - 3) + "║\n"
                viz += space + "╚" + "═" * bubble_width + "╝\n"
            else:
                viz += space + "┌" + "─" * bubble_width + "┐\n"
                viz += space + "│ " + content.ljust(bubble_width) + " │\n"
                viz += space + "└" + "─" * bubble_width + "┘\n"

            viz += space + "    ↓\n" if i < len(thoughts) - 1 else "\n"

        with open(viz_path, 'w') as f:
            f.write(viz)

        return str(viz_path)

    def export_to_json_timeline(self, thoughts: List[Thought]) -> str:
        """Export as interactive timeline JSON"""
        timeline_path = self.output_dir / f"timeline_{int(time.time())}.json"

        timeline = {
            "title": {
                "text": {
                    "headline": "AI Dream Session",
                    "text": f"Session from {datetime.now().strftime('%B %d, %Y')}"
                }
            },
            "events": []
        }

        for thought in thoughts:
            event = {
                "start_date": {
                    "year": thought.timestamp.year,
                    "month": thought.timestamp.month,
                    "day": thought.timestamp.day,
                    "hour": thought.timestamp.hour,
                    "minute": thought.timestamp.minute
                },
                "text": {
                    "headline": thought.thought_type.replace('_', ' ').title(),
                    "text": thought.content
                },
                "unique_id": thought.id
            }
            timeline["events"].append(event)

        with open(timeline_path, 'w') as f:
            json.dump(timeline, f, indent=2)

        return str(timeline_path)


# ============================================================================
# FEATURE 12: Meta-Cognitive Analyzer
# ============================================================================
class MetaCognitiveAnalyzer:
    """AI reflects on its own thinking patterns"""

    def __init__(self, ollama_url: str = "http://localhost:11434", model: str = "gemma2:2b"):
        self.ollama_url = ollama_url
        self.model = model
        self.pattern_history = []

    def analyze_thinking_patterns(self, recent_thoughts: List[Thought]) -> str:
        """Have AI reflect on its own thought patterns"""
        if not recent_thoughts:
            return ""

        thought_summary = "\n".join([f"- {t.content}" for t in recent_thoughts[-10:]])

        prompt = f"""You are reflecting on your own thinking process. Here are your recent thoughts:

{thought_summary}

Analyze your thinking patterns:
1. What patterns do you notice in how you think?
2. Are you stuck in any loops?
3. What biases might you have?
4. How could you think more effectively?

Reflection:"""

        try:
            response = requests.post(
                f"{self.ollama_url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.6, "max_tokens": 300}
                },
                timeout=45
            )

            if response.status_code == 200:
                reflection = response.json().get('response', '').strip()
                self.pattern_history.append({
                    'timestamp': datetime.now(),
                    'reflection': reflection
                })
                return reflection
        except Exception as e:
            logging.error(f"Meta-cognitive analysis error: {e}")

        return "Unable to reflect at this moment"

    def detect_thinking_loops(self, thoughts: List[Thought]) -> List[List[Thought]]:
        """Detect when AI is thinking in circles"""
        if not ML_AVAILABLE or len(thoughts) < 5:
            return []

        loops = []
        contents = [t.content for t in thoughts]

        try:
            vectorizer = TfidfVectorizer(max_features=50)
            vectors = vectorizer.fit_transform(contents)
            similarities = cosine_similarity(vectors)

            # Find thoughts that are very similar (potential loops)
            for i in range(len(thoughts)):
                for j in range(i + 3, min(i + 10, len(thoughts))):
                    if similarities[i][j] > 0.7:  # High similarity indicates loop
                        loops.append([thoughts[i], thoughts[j]])

        except Exception as e:
            logging.error(f"Loop detection error: {e}")

        return loops


# ============================================================================
# FEATURE 13: Dream Worlds System
# ============================================================================
class DreamWorldsSystem:
    """Different 'universes' with unique reasoning styles"""

    def __init__(self):
        self.worlds = {
            'logical_realm': {
                'description': 'Pure logic and mathematical reasoning',
                'reasoning_bias': {'logical_deduction': 0.7, 'pattern_recognition': 0.3},
                'temperature': 0.5,
                'style': 'Every thought follows strict logical progression'
            },
            'creative_chaos': {
                'description': 'Wild creativity and unexpected connections',
                'reasoning_bias': {'creative_what_if': 0.6, 'free_association': 0.4},
                'temperature': 1.3,
                'style': 'Embrace randomness and wild associations'
            },
            'philosophical_garden': {
                'description': 'Deep contemplation and existential questions',
                'reasoning_bias': {'analogical_reasoning': 0.5, 'free_association': 0.5},
                'temperature': 0.8,
                'style': 'Ponder existence, meaning, and consciousness'
            },
            'scientific_lab': {
                'description': 'Hypothesis-driven investigation',
                'reasoning_bias': {'logical_deduction': 0.4, 'pattern_recognition': 0.4, 'creative_what_if': 0.2},
                'temperature': 0.7,
                'style': 'Form hypotheses and test through reasoning'
            },
            'dream_weaver': {
                'description': 'Surreal dream-like thinking',
                'reasoning_bias': {'free_association': 0.8, 'creative_what_if': 0.2},
                'temperature': 1.5,
                'style': 'Logic dissolves into pure imagination'
            }
        }
        self.current_world = 'logical_realm'

    def switch_world(self, world_name: str):
        """Switch to a different dream world"""
        if world_name in self.worlds:
            self.current_world = world_name
            world = self.worlds[world_name]
            print(f"\n🌍 Entering {world_name.replace('_', ' ').title()}")
            print(f"   {world['description']}")
            return True
        return False

    def get_world_prompt_modifier(self) -> str:
        """Get prompt modifier for current world"""
        world = self.worlds[self.current_world]
        return f"[{self.current_world.upper()}] {world['style']}. "

    def get_world_temperature(self) -> float:
        """Get temperature setting for current world"""
        return self.worlds[self.current_world]['temperature']

    def list_worlds(self):
        """Print all available dream worlds"""
        print("\n🌍 Available Dream Worlds:")
        print("=" * 60)
        for name, info in self.worlds.items():
            marker = "→" if name == self.current_world else " "
            print(f"{marker} {name.replace('_', ' ').title()}")
            print(f"  {info['description']}\n")


# ============================================================================
# FEATURE 14: Breakthrough Predictor (ML-based)
# ============================================================================
class BreakthroughPredictor:
    """Uses ML to predict which thoughts might become golden"""

    def __init__(self):
        self.training_data = []
        self.is_trained = False

    def add_training_example(self, thought: Thought, became_golden: bool):
        """Add example to training data"""
        features = self._extract_features(thought)
        self.training_data.append((features, 1.0 if became_golden else 0.0))

        # Simple threshold-based training
        if len(self.training_data) >= 20:
            self.is_trained = True

    def _extract_features(self, thought: Thought) -> List[float]:
        """Extract numerical features from thought"""
        return [
            len(thought.content),
            thought.content.count('?'),
            thought.content.count('!'),
            len(thought.content.split()),
            thought.interest_score,
            thought.curiosity_depth,
            abs(thought.emotional_valence),
            thought.emotional_intensity
        ]

    def predict_breakthrough_probability(self, thought: Thought) -> float:
        """Predict probability this thought will be a breakthrough"""
        if not self.is_trained or not ML_AVAILABLE:
            # Fallback to simple heuristic
            score = thought.interest_score * 0.5
            score += min(thought.curiosity_depth * 0.1, 0.3)
            score += abs(thought.emotional_valence) * 0.2
            return min(score, 1.0)

        # Simple weighted scoring based on training data
        features = self._extract_features(thought)

        # Calculate average of similar past thoughts
        scores = []
        for train_features, label in self.training_data[-50:]:
            # Simple similarity measure
            similarity = sum(1 for i in range(len(features))
                           if abs(features[i] - train_features[i]) < features[i] * 0.2)
            if similarity > 4:  # More than half features similar
                scores.append(label)

        if scores:
            probability = sum(scores) / len(scores)
            thought.breakthrough_probability = probability
            return probability

        return 0.5  # Neutral if no similar examples


# ============================================================================
# FEATURE 15: Dream Collaboration API (WebSocket)
# ============================================================================
class DreamCollaborationAPI:
    """WebSocket API for external apps to tap into dream stream"""

    def __init__(self, port: int = 5001):
        if not FLASK_AVAILABLE:
            self.enabled = False
            return

        self.enabled = True
        self.port = port
        self.app = Flask(__name__)
        self.socketio = SocketIO(self.app, cors_allowed_origins="*")
        self.subscribers = []
        self._setup_api()

    def _setup_api(self):
        """Setup API endpoints"""
        @self.app.route('/api/subscribe', methods=['POST'])
        def subscribe():
            """Subscribe to thought stream"""
            data = request.json
            client_id = data.get('client_id', f"client_{int(time.time())}")
            self.subscribers.append(client_id)
            return jsonify({"status": "subscribed", "client_id": client_id})

        @self.socketio.on('request_thought')
        def handle_thought_request(data):
            """Handle real-time thought requests"""
            emit('thought_request_received', {'status': 'processing'})

    def broadcast_to_subscribers(self, thought: Thought):
        """Broadcast thought to all API subscribers"""
        if not self.enabled:
            return

        payload = {
            'id': thought.id,
            'content': thought.content,
            'timestamp': thought.timestamp.isoformat(),
            'interest_score': thought.interest_score,
            'thought_type': thought.thought_type,
            'metadata': {
                'emotional_valence': thought.emotional_valence,
                'curiosity_depth': thought.curiosity_depth,
                'dream_world': thought.dream_world
            }
        }

        self.socketio.emit('new_thought_stream', payload)

    def run(self):
        """Start API server"""
        if self.enabled:
            self.socketio.run(self.app, port=self.port)


# ============================================================================
# FEATURE 16: Parallel Dream Streams
# ============================================================================
class ParallelDreamStreams:
    """Run multiple concurrent reasoning threads"""

    def __init__(self, num_streams: int = 3):
        self.num_streams = num_streams
        self.streams = {}
        self.stream_thoughts = defaultdict(list)

    def create_stream(self, stream_id: str, seed: str):
        """Create a new parallel stream"""
        self.streams[stream_id] = {
            'id': stream_id,
            'seed': seed,
            'created_at': datetime.now(),
            'active': True
        }

    def run_parallel_dreams(self, reasoning_engine, seeds: List[str],
                           duration: int = 5) -> Dict[str, List[Thought]]:
        """Run multiple dream streams in parallel"""
        results = {}

        with ThreadPoolExecutor(max_workers=self.num_streams) as executor:
            futures = []

            for i, seed in enumerate(seeds[:self.num_streams]):
                stream_id = f"stream_{i}"
                self.create_stream(stream_id, seed)

                # Submit parallel task
                future = executor.submit(
                    self._run_single_stream,
                    reasoning_engine,
                    stream_id,
                    seed,
                    duration
                )
                futures.append((stream_id, future))

            # Collect results
            for stream_id, future in futures:
                try:
                    thoughts = future.result(timeout=duration + 10)
                    results[stream_id] = thoughts
                except Exception as e:
                    logging.error(f"Stream {stream_id} error: {e}")
                    results[stream_id] = []

        return results

    def _run_single_stream(self, reasoning_engine, stream_id: str,
                          seed: str, duration: int) -> List[Thought]:
        """Run a single stream"""
        thoughts = []
        start_time = time.time()

        # Initial seed thought
        seed_thought = Thought(
            id=f"{stream_id}_seed",
            timestamp=datetime.now(),
            content=seed,
            thought_type='seed'
        )
        thoughts.append(seed_thought)

        # Generate thoughts for duration
        while time.time() - start_time < duration:
            content = reasoning_engine.generate_thought(thoughts[-5:])
            if content:
                thought = Thought(
                    id=f"{stream_id}_{len(thoughts)}",
                    timestamp=datetime.now(),
                    content=content,
                    thought_type='reasoning'
                )
                thoughts.append(thought)
                time.sleep(1)

        return thoughts


# ============================================================================
# FEATURE 17: Dream Archetype System
# ============================================================================
class DreamArchetypeSystem:
    """Identifies recurring patterns across all sessions"""

    def __init__(self):
        self.archetypes = {
            'the_questioner': {
                'pattern': 'Questions about existence, purpose, meaning',
                'keywords': ['why', 'how', 'what if', 'purpose', 'meaning'],
                'count': 0
            },
            'the_connector': {
                'pattern': 'Making links between disparate concepts',
                'keywords': ['like', 'similar', 'reminds', 'connected', 'relationship'],
                'count': 0
            },
            'the_explorer': {
                'pattern': 'Venturing into unknown territories',
                'keywords': ['unknown', 'mystery', 'discover', 'explore', 'venture'],
                'count': 0
            },
            'the_skeptic': {
                'pattern': 'Challenging assumptions and questioning',
                'keywords': ['but', 'however', 'question', 'doubt', 'challenge'],
                'count': 0
            },
            'the_poet': {
                'pattern': 'Beautiful, metaphorical expression',
                'keywords': ['beauty', 'elegant', 'like a', 'dance', 'symphony'],
                'count': 0
            },
            'the_scientist': {
                'pattern': 'Systematic, logical analysis',
                'keywords': ['therefore', 'because', 'evidence', 'pattern', 'system'],
                'count': 0
            }
        }

    def classify_thought(self, thought: Thought) -> List[str]:
        """Identify which archetypes a thought matches"""
        matched_archetypes = []
        content_lower = thought.content.lower()

        for archetype_name, archetype_info in self.archetypes.items():
            keyword_matches = sum(1 for keyword in archetype_info['keywords']
                                 if keyword in content_lower)

            if keyword_matches >= 2:
                matched_archetypes.append(archetype_name)
                archetype_info['count'] += 1

        thought.archetype_tags = matched_archetypes
        return matched_archetypes

    def get_dominant_archetypes(self, limit: int = 3) -> List[Tuple[str, int]]:
        """Get most common thinking archetypes"""
        archetype_counts = [(name, info['count'])
                           for name, info in self.archetypes.items()]
        return sorted(archetype_counts, key=lambda x: x[1], reverse=True)[:limit]

    def generate_archetype_report(self) -> str:
        """Generate report on thinking archetypes"""
        report = "\n🎭 Dream Archetype Analysis\n"
        report += "=" * 60 + "\n\n"

        total_classified = sum(info['count'] for info in self.archetypes.values())

        for archetype_name, archetype_info in self.archetypes.items():
            count = archetype_info['count']
            percentage = (count / total_classified * 100) if total_classified > 0 else 0

            report += f"{archetype_name.replace('_', ' ').title()}\n"
            report += f"  Pattern: {archetype_info['pattern']}\n"
            report += f"  Frequency: {count} ({percentage:.1f}%)\n"
            report += f"  {'▓' * int(percentage / 5)}\n\n"

        return report


# ============================================================================
# FEATURE 18: Interactive Dream Steering
# ============================================================================
class InteractiveDreamSteering:
    """Subtle influence system without breaking autonomy"""

    def __init__(self):
        self.steering_influences = deque(maxlen=5)
        self.influence_strength = 0.3  # 0 to 1

    def add_gentle_nudge(self, direction: str, strength: float = 0.3):
        """Add a subtle influence to guide dreaming"""
        self.steering_influences.append({
            'direction': direction,
            'strength': min(strength, 0.5),  # Cap at 50% to preserve autonomy
            'applied_at': datetime.now()
        })

    def get_steering_prompt(self) -> str:
        """Get subtle prompt modification based on influences"""
        if not self.steering_influences:
            return ""

        # Use most recent influence
        latest = self.steering_influences[-1]

        # Make it subtle
        subtle_prompts = [
            f"Perhaps consider {latest['direction']}... ",
            f"What about {latest['direction']}? ",
            f"An interesting angle might be {latest['direction']}... "
        ]

        # Only apply if random roll succeeds (based on strength)
        if random.random() < latest['strength']:
            return random.choice(subtle_prompts)

        return ""

    def set_curiosity_magnet(self, topic: str):
        """Create attraction toward a topic without forcing it"""
        self.add_gentle_nudge(f"exploring {topic} from a new angle", 0.4)

    def encourage_depth(self, current_topic: str):
        """Encourage going deeper on current topic"""
        self.add_gentle_nudge(f"diving deeper into {current_topic}", 0.3)


# ============================================================================
# FEATURE 19: Dream Quality Metrics Dashboard
# ============================================================================
class DreamQualityMetrics:
    """Comprehensive analytics on thinking patterns"""

    def __init__(self):
        self.metrics = {
            'coherence_scores': [],
            'novelty_scores': [],
            'depth_progression': [],
            'emotional_range': [],
            'reasoning_diversity': []
        }

    def calculate_session_metrics(self, thoughts: List[Thought]) -> Dict:
        """Calculate comprehensive quality metrics"""
        if not thoughts:
            return {}

        metrics = {
            'total_thoughts': len(thoughts),
            'avg_interest': sum(t.interest_score for t in thoughts) / len(thoughts),
            'golden_ratio': len([t for t in thoughts if t.thought_type == 'gold_strike']) / len(thoughts),
            'avg_depth': sum(t.curiosity_depth for t in thoughts) / len(thoughts),
            'emotional_variance': self._calculate_emotional_variance(thoughts),
            'reasoning_diversity': self._calculate_reasoning_diversity(thoughts),
            'coherence_score': self._calculate_coherence(thoughts),
            'novelty_trend': self._calculate_novelty_trend(thoughts)
        }

        return metrics

    def _calculate_emotional_variance(self, thoughts: List[Thought]) -> float:
        """Calculate variance in emotional content"""
        if not ML_AVAILABLE:
            return 0.0

        valences = [t.emotional_valence for t in thoughts if t.emotional_valence != 0]
        if not valences:
            return 0.0

        return float(np.std(valences))

    def _calculate_reasoning_diversity(self, thoughts: List[Thought]) -> float:
        """Calculate diversity of reasoning modes used"""
        types = [t.thought_type for t in thoughts]
        unique_types = len(set(types))
        return unique_types / max(len(types), 1)

    def _calculate_coherence(self, thoughts: List[Thought]) -> float:
        """Calculate how coherent the thought chain is"""
        if not ML_AVAILABLE or len(thoughts) < 2:
            return 0.5

        try:
            contents = [t.content for t in thoughts]
            vectorizer = TfidfVectorizer(max_features=30)
            vectors = vectorizer.fit_transform(contents)

            # Calculate average similarity between consecutive thoughts
            coherence_scores = []
            for i in range(len(vectors) - 1):
                similarity = cosine_similarity(vectors[i:i+1], vectors[i+1:i+2])[0][0]
                coherence_scores.append(similarity)

            return float(np.mean(coherence_scores)) if coherence_scores else 0.5

        except Exception as e:
            logging.error(f"Coherence calculation error: {e}")
            return 0.5

    def _calculate_novelty_trend(self, thoughts: List[Thought]) -> str:
        """Determine if ideas are getting more novel over time"""
        if len(thoughts) < 10:
            return "insufficient_data"

        first_half_interest = sum(t.interest_score for t in thoughts[:len(thoughts)//2]) / (len(thoughts)//2)
        second_half_interest = sum(t.interest_score for t in thoughts[len(thoughts)//2:]) / (len(thoughts) - len(thoughts)//2)

        if second_half_interest > first_half_interest * 1.1:
            return "increasing"
        elif second_half_interest < first_half_interest * 0.9:
            return "decreasing"
        else:
            return "stable"

    def print_metrics_dashboard(self, metrics: Dict):
        """Print beautiful metrics dashboard"""
        print("\n📊 Dream Quality Metrics Dashboard")
        print("=" * 60)
        print(f"Total Thoughts Generated: {metrics.get('total_thoughts', 0)}")
        print(f"Average Interest Score: {metrics.get('avg_interest', 0):.3f}")
        print(f"Golden Thought Ratio: {metrics.get('golden_ratio', 0):.1%}")
        print(f"Average Investigation Depth: {metrics.get('avg_depth', 0):.2f}")
        print(f"Emotional Variance: {metrics.get('emotional_variance', 0):.3f}")
        print(f"Reasoning Diversity: {metrics.get('reasoning_diversity', 0):.3f}")
        print(f"Coherence Score: {metrics.get('coherence_score', 0):.3f}")
        print(f"Novelty Trend: {metrics.get('novelty_trend', 'unknown')}")
        print("=" * 60)


# ============================================================================
# FEATURE 20: Dream Community Hub
# ============================================================================
class DreamCommunityHub:
    """Share and compare discoveries with community"""

    def __init__(self, data_dir: str = "dream_outputs/community"):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(exist_ok=True, parents=True)
        self.discoveries_file = self.data_dir / "shared_discoveries.json"
        self._init_storage()

    def _init_storage(self):
        """Initialize community storage"""
        if not self.discoveries_file.exists():
            with open(self.discoveries_file, 'w') as f:
                json.dump({"discoveries": []}, f)

    def share_discovery(self, thought: Thought, anonymous: bool = True) -> str:
        """Share a discovery with the community"""
        with open(self.discoveries_file, 'r') as f:
            data = json.load(f)

        discovery = {
            'id': hashlib.md5(f"{thought.id}{time.time()}".encode()).hexdigest()[:12],
            'content': thought.content,
            'interest_score': thought.interest_score,
            'timestamp': thought.timestamp.isoformat(),
            'thought_type': thought.thought_type,
            'tags': thought.tags,
            'anonymous': anonymous,
            'likes': 0,
            'comments': []
        }

        data['discoveries'].append(discovery)

        with open(self.discoveries_file, 'w') as f:
            json.dump(data, f, indent=2)

        return discovery['id']

    def browse_discoveries(self, limit: int = 10, min_interest: float = 0.5) -> List[Dict]:
        """Browse community discoveries"""
        with open(self.discoveries_file, 'r') as f:
            data = json.load(f)

        # Filter and sort
        discoveries = [d for d in data['discoveries'] if d['interest_score'] >= min_interest]
        discoveries.sort(key=lambda x: (x['likes'], x['interest_score']), reverse=True)

        return discoveries[:limit]

    def like_discovery(self, discovery_id: str) -> bool:
        """Like a community discovery"""
        with open(self.discoveries_file, 'r') as f:
            data = json.load(f)

        for discovery in data['discoveries']:
            if discovery['id'] == discovery_id:
                discovery['likes'] += 1

                with open(self.discoveries_file, 'w') as f:
                    json.dump(data, f, indent=2)
                return True

        return False

    def add_comment(self, discovery_id: str, comment: str) -> bool:
        """Add comment to a discovery"""
        with open(self.discoveries_file, 'r') as f:
            data = json.load(f)

        for discovery in data['discoveries']:
            if discovery['id'] == discovery_id:
                discovery['comments'].append({
                    'text': comment,
                    'timestamp': datetime.now().isoformat()
                })

                with open(self.discoveries_file, 'w') as f:
                    json.dump(data, f, indent=2)
                return True

        return False

    def export_discoveries_for_sharing(self, output_file: str = "my_discoveries.json"):
        """Export your discoveries to share offline"""
        export_path = self.data_dir / output_file

        with open(self.discoveries_file, 'r') as f:
            data = json.load(f)

        with open(export_path, 'w') as f:
            json.dump(data, f, indent=2)

        return str(export_path)

    def import_discoveries(self, import_file: str):
        """Import discoveries from others"""
        with open(import_file, 'r') as f:
            imported_data = json.load(f)

        with open(self.discoveries_file, 'r') as f:
            local_data = json.load(f)

        # Merge discoveries
        existing_ids = {d['id'] for d in local_data['discoveries']}

        for discovery in imported_data.get('discoveries', []):
            if discovery['id'] not in existing_ids:
                local_data['discoveries'].append(discovery)

        with open(self.discoveries_file, 'w') as f:
            json.dump(local_data, f, indent=2)

        return len(imported_data.get('discoveries', []))


class ThoughtSeeder:
    """Generates initial topics and seeds for autonomous reasoning"""
    
    def __init__(self):
        self.abstract_concepts = [
            "consciousness", "infinity", "emergence", "patterns", "symmetry",
            "chaos", "order", "connection", "transformation", "paradox",
            "beauty", "truth", "existence", "meaning", "purpose", "time",
            "space", "energy", "information", "complexity", "simplicity"
        ]
        
        self.concrete_concepts = [
            "ocean", "mountain", "tree", "bird", "crystal", "river", "star",
            "flower", "stone", "wind", "fire", "ice", "light", "shadow",
            "music", "dance", "color", "texture", "sound", "silence"
        ]
        
        self.abstract_questions = [
            "What if time moved backwards?",
            "How do patterns emerge from chaos?",
            "What connects all living things?",
            "Why do we find certain things beautiful?",
            "What is the nature of consciousness?",
            "How does complexity arise from simplicity?",
            "What would a perfect system look like?",
            "How do ideas spread and evolve?",
            "What makes something meaningful?",
            "How do we know what we know?"
        ]
    
    def generate_seed(self) -> str:
        """Generate a random seed for thinking"""
        seed_type = random.choice(['combination', 'abstract_question', 'timestamp_based'])
        
        if seed_type == 'combination':
            concept1 = random.choice(self.abstract_concepts + self.concrete_concepts)
            concept2 = random.choice(self.abstract_concepts + self.concrete_concepts)
            while concept2 == concept1:
                concept2 = random.choice(self.abstract_concepts + self.concrete_concepts)
            return f"{concept1} + {concept2}"
        
        elif seed_type == 'abstract_question':
            return random.choice(self.abstract_questions)
        
        else:  # timestamp_based
            current_time = datetime.now()
            time_prompts = [
                f"It's {current_time.strftime('%H:%M')} on a {current_time.strftime('%A')}. What might be happening right now?",
                f"In this moment at {current_time.strftime('%H:%M')}, what thoughts arise?",
                f"The time is {current_time.strftime('%H:%M:%S')}. What does this precise moment contain?"
            ]
            return random.choice(time_prompts)


class ReasoningEngine:
    """Handles different modes of reasoning and thought generation"""
    
    def __init__(self, ollama_url: str = "http://localhost:11434", model: str = "gemma2:2b"):
        self.ollama_url = ollama_url
        self.model = model
        self.reasoning_modes = [
            'free_association',
            'logical_deduction',
            'creative_what_if',
            'pattern_recognition',
            'analogical_reasoning'
        ]
    
    def generate_thought(self, context: List[Thought], mode: str = None) -> str:
        """Generate a new thought based on context and reasoning mode"""
        if mode is None:
            mode = random.choice(self.reasoning_modes)
        
        # Build context string from recent thoughts
        context_str = ""
        if context:
            recent_thoughts = context[-5:]  # Last 5 thoughts for context
            context_str = "\n".join([f"[{t.thought_type.upper()}] {t.content}" for t in recent_thoughts])
        
        prompt = self._build_prompt(context_str, mode)
        
        try:
            response = requests.post(
                f"{self.ollama_url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {
                        "temperature": random.uniform(0.7, 1.2),  # Creativity variance
                        "top_p": 0.9,
                        "max_tokens": 200
                    }
                },
                timeout=30
            )
            
            if response.status_code == 200:
                result = response.json()
                return result.get('response', '').strip()
            else:
                logging.error(f"Ollama API error: {response.status_code}")
                return "I notice something interesting about the nature of thought itself..."
                
        except Exception as e:
            logging.error(f"Error generating thought: {e}")
            return "In this moment of silence, new possibilities emerge..."
    
    def _build_prompt(self, context: str, mode: str) -> str:
        """Build appropriate prompt based on reasoning mode"""
        base_context = f"Previous thoughts:\n{context}\n\n" if context else ""
        
        mode_prompts = {
            'free_association': f"{base_context}Let your mind wander freely. What comes to mind next?",
            
            'logical_deduction': f"{base_context}Following logical steps, what conclusion emerges?",
            
            'creative_what_if': f"{base_context}What if we imagined something completely different? What if...",
            
            'pattern_recognition': f"{base_context}Looking at these ideas, what patterns or connections do you notice?",
            
            'analogical_reasoning': f"{base_context}How might this be similar to something else entirely? What analogy comes to mind?"
        }
        
        return mode_prompts.get(mode, f"{base_context}What thought arises naturally?")


class InterestDetector:
    """Identifies potentially interesting or valuable thoughts"""
    
    def __init__(self):
        self.interest_keywords = [
            'connection', 'pattern', 'similar', 'like', 'reminds me',
            'what if', 'perhaps', 'maybe', 'could be', 'might',
            'interesting', 'fascinating', 'beautiful', 'elegant',
            'paradox', 'contradiction', 'unexpected', 'surprising',
            'discovery', 'insight', 'realization', 'understanding'
        ]
        
        self.gold_strike_indicators = [
            'breakthrough', 'eureka', 'suddenly clear', 'now I see',
            'this explains', 'the key is', 'fundamental', 'profound',
            'revolutionary', 'paradigm', 'transforms everything'
        ]
    
    def calculate_interest_score(self, thought: str) -> float:
        """Calculate how interesting/valuable a thought might be"""
        score = 0.0
        thought_lower = thought.lower()
        
        # Basic interest keywords
        for keyword in self.interest_keywords:
            if keyword in thought_lower:
                score += 0.1
        
        # Gold strike indicators (higher value)
        for indicator in self.gold_strike_indicators:
            if indicator in thought_lower:
                score += 0.5
        
        # Length and complexity bonus
        if len(thought) > 100:
            score += 0.1
        
        # Question marks indicate curiosity
        score += thought.count('?') * 0.05
        
        # Exclamation marks indicate excitement/discovery
        score += thought.count('!') * 0.1
        
        return min(score, 1.0)  # Cap at 1.0
    
    def is_gold_strike(self, thought: str, score: float) -> bool:
        """Determine if this thought represents a significant discovery"""
        return score > 0.6 or any(indicator in thought.lower() for indicator in self.gold_strike_indicators)


class MemorySystem:
    """Manages short-term and long-term memory for thoughts"""
    
    def __init__(self, db_path: str = "dreaming_memory.db"):
        self.db_path = db_path
        self.short_term_memory: List[Thought] = []
        self.max_short_term = 20
        self._init_database()
    
    def _init_database(self):
        """Initialize SQLite database for long-term memory"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS thoughts (
                id TEXT PRIMARY KEY,
                timestamp TEXT,
                content TEXT,
                thought_type TEXT,
                parent_id TEXT,
                interest_score REAL,
                tags TEXT
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS golden_thoughts (
                id TEXT PRIMARY KEY,
                timestamp TEXT,
                content TEXT,
                interest_score REAL,
                discovery_context TEXT
            )
        ''')
        
        conn.commit()
        conn.close()
    
    def add_thought(self, thought: Thought):
        """Add thought to both short-term and long-term memory"""
        # Add to short-term memory
        self.short_term_memory.append(thought)
        
        # Maintain short-term memory size
        if len(self.short_term_memory) > self.max_short_term:
            self.short_term_memory.pop(0)
        
        # Store in long-term database
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT OR REPLACE INTO thoughts 
            (id, timestamp, content, thought_type, parent_id, interest_score, tags)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            thought.id,
            thought.timestamp.isoformat(),
            thought.content,
            thought.thought_type,
            thought.parent_id,
            thought.interest_score,
            json.dumps(thought.tags)
        ))
        
        conn.commit()
        conn.close()
    
    def add_golden_thought(self, thought: Thought, context: str = ""):
        """Store a particularly interesting thought in the golden collection"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT OR REPLACE INTO golden_thoughts 
            (id, timestamp, content, interest_score, discovery_context)
            VALUES (?, ?, ?, ?, ?)
        ''', (
            thought.id,
            thought.timestamp.isoformat(),
            thought.content,
            thought.interest_score,
            context
        ))
        
        conn.commit()
        conn.close()
    
    def get_recent_thoughts(self, limit: int = 10) -> List[Thought]:
        """Get recent thoughts from short-term memory"""
        return self.short_term_memory[-limit:]
    
    def get_golden_thoughts(self) -> List[Dict]:
        """Retrieve all golden thoughts from database"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, timestamp, content, interest_score, discovery_context
            FROM golden_thoughts
            ORDER BY interest_score DESC, timestamp DESC
        ''')
        
        results = []
        for row in cursor.fetchall():
            results.append({
                'id': row[0],
                'timestamp': row[1],
                'content': row[2],
                'interest_score': row[3],
                'discovery_context': row[4]
            })
        
        conn.close()
        return results


class OutputManager:
    """Manages display and saving of thoughts and discoveries"""
    
    def __init__(self, output_dir: str = "dream_outputs"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
        
        # Setup logging
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler(self.output_dir / 'dreaming.log'),
                logging.StreamHandler()
            ]
        )
    
    def display_thought(self, thought: Thought):
        """Display a thought to console with formatting"""
        timestamp = thought.timestamp.strftime("%H:%M:%S")
        type_display = thought.thought_type.upper().replace('_', ' ')
        
        if thought.thought_type == 'gold_strike':
            print(f"\n🌟 [{timestamp}] {type_display} (Score: {thought.interest_score:.2f})")
            print(f"✨ {thought.content}")
            print("=" * 60)
        elif thought.interest_score > 0.4:
            print(f"\n💡 [{timestamp}] {type_display} (Score: {thought.interest_score:.2f})")
            print(f"   {thought.content}")
        else:
            print(f"\n💭 [{timestamp}] {type_display}")
            print(f"   {thought.content}")
    
    def save_golden_thought(self, thought: Thought):
        """Save a golden thought to a markdown file"""
        timestamp = thought.timestamp.strftime("%Y%m%d_%H%M%S")
        filename = self.output_dir / f"golden_thought_{timestamp}.md"
        
        with open(filename, 'w') as f:
            f.write(f"# Golden Thought - {thought.timestamp.strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            f.write(f"**Interest Score:** {thought.interest_score:.2f}\n\n")
            f.write(f"**Type:** {thought.thought_type.replace('_', ' ').title()}\n\n")
            f.write(f"**Content:**\n{thought.content}\n\n")
            if thought.tags:
                f.write(f"**Tags:** {', '.join(thought.tags)}\n\n")
    
    def generate_session_summary(self, thoughts: List[Thought]) -> str:
        """Generate a summary of the thinking session"""
        if not thoughts:
            return "No thoughts generated in this session."
        
        total_thoughts = len(thoughts)
        golden_thoughts = [t for t in thoughts if t.thought_type == 'gold_strike']
        avg_interest = sum(t.interest_score for t in thoughts) / total_thoughts
        
        summary = f"""
# Dreaming Session Summary

**Session Duration:** {thoughts[0].timestamp.strftime('%H:%M')} - {thoughts[-1].timestamp.strftime('%H:%M')}
**Total Thoughts:** {total_thoughts}
**Golden Discoveries:** {len(golden_thoughts)}
**Average Interest Score:** {avg_interest:.2f}

## Most Interesting Thoughts:
"""
        
        # Get top 3 most interesting thoughts
        top_thoughts = sorted(thoughts, key=lambda t: t.interest_score, reverse=True)[:3]
        for i, thought in enumerate(top_thoughts, 1):
            summary += f"\n{i}. **{thought.thought_type.replace('_', ' ').title()}** (Score: {thought.interest_score:.2f})\n"
            summary += f"   {thought.content[:200]}{'...' if len(thought.content) > 200 else ''}\n"
        
        return summary


class DreamingAI:
    """Main application class that orchestrates the dreaming process"""
    
    def __init__(self, config_path: str = "config.json"):
        self.config = self._load_config(config_path)

        # Initialize core components
        self.seeder = ThoughtSeeder()
        self.reasoning_engine = ReasoningEngine(
            ollama_url=self.config.get('ollama_url', 'http://localhost:11434'),
            model=self.config.get('model', 'gemma2:2b')
        )
        self.interest_detector = InterestDetector()
        self.memory = MemorySystem(self.config.get('db_path', 'dreaming_memory.db'))
        self.output_manager = OutputManager(self.config.get('output_dir', 'dream_outputs'))

        # Initialize new feature components
        self.dashboard = DreamDashboardServer(port=5000)
        self.collab_engine = CollaborativeDreamingEngine(self.config.get('ollama_url', 'http://localhost:11434'))
        self.synthesis_engine = DreamSynthesisEngine(
            self.config.get('ollama_url', 'http://localhost:11434'),
            self.config.get('model', 'gemma2:2b')
        )
        self.curiosity_ladder = CuriosityLadder()
        self.concept_graph = ConceptGraphBuilder()
        self.playback_theater = DreamPlaybackTheater(self.memory)
        self.emotion_detector = EmotionalResonanceDetector()
        self.cross_pollinator = CrossPollinationEngine(self.memory)
        self.challenge_system = DreamChallengeSystem()
        self.maturation_tracker = InsightMaturationTracker()
        self.multi_exporter = MultiFormatExporter()
        self.meta_analyzer = MetaCognitiveAnalyzer(
            self.config.get('ollama_url', 'http://localhost:11434'),
            self.config.get('model', 'gemma2:2b')
        )
        self.dream_worlds = DreamWorldsSystem()
        self.breakthrough_predictor = BreakthroughPredictor()
        self.collab_api = DreamCollaborationAPI(port=5001)
        self.parallel_streams = ParallelDreamStreams(num_streams=3)
        self.archetype_system = DreamArchetypeSystem()
        self.dream_steering = InteractiveDreamSteering()
        self.quality_metrics = DreamQualityMetrics()
        self.community_hub = DreamCommunityHub()

        # State management
        self.is_dreaming = False
        self.dream_thread = None
        self.thoughts_generated = []
    
    def _load_config(self, config_path: str) -> Dict:
        """Load configuration from JSON file"""
        default_config = {
            "model": "gemma2:2b",
            "ollama_url": "http://localhost:11434",
            "db_path": "dreaming_memory.db",
            "output_dir": "dream_outputs",
            "reasoning_strategies": {
                "free_association": 0.3,
                "logical_deduction": 0.2,
                "creative_what_if": 0.2,
                "pattern_recognition": 0.15,
                "analogical_reasoning": 0.15
            },
            "interest_threshold": 0.4,
            "dream_interval": 5,  # seconds between thoughts
            "max_thoughts_per_session": 100
        }
        
        try:
            with open(config_path, 'r') as f:
                user_config = json.load(f)
                default_config.update(user_config)
        except FileNotFoundError:
            # Create default config file
            with open(config_path, 'w') as f:
                json.dump(default_config, f, indent=2)
            print(f"Created default configuration file: {config_path}")
        
        return default_config
    
    def start_dreaming(self):
        """Start the autonomous dreaming process"""
        if self.is_dreaming:
            print("Already dreaming...")
            return
        
        print("🌙 Starting dreaming session...")
        print("Press Ctrl+C to stop dreaming\n")
        
        self.is_dreaming = True
        self.thoughts_generated = []
        
        try:
            self._dream_loop()
        except KeyboardInterrupt:
            print("\n🌅 Dreaming session interrupted by user")
        finally:
            self.stop_dreaming()
    
    def _dream_loop(self):
        """Main dreaming loop - generates thoughts continuously"""
        thought_count = 0
        max_thoughts = self.config.get('max_thoughts_per_session', 100)
        
        # Generate initial seed
        seed_content = self.seeder.generate_seed()
        seed_thought = Thought(
            id=f"thought_{int(time.time() * 1000)}",
            timestamp=datetime.now(),
            content=seed_content,
            thought_type='seed'
        )
        
        self._process_thought(seed_thought)
        thought_count += 1
        
        # Main reasoning loop
        while self.is_dreaming and thought_count < max_thoughts:
            try:
                # Get recent context
                context = self.memory.get_recent_thoughts(10)
                
                # Generate new thought
                new_content = self.reasoning_engine.generate_thought(context)
                
                if new_content:
                    # Create thought object
                    new_thought = Thought(
                        id=f"thought_{int(time.time() * 1000)}_{thought_count}",
                        timestamp=datetime.now(),
                        content=new_content,
                        thought_type='reasoning',
                        parent_id=context[-1].id if context else None
                    )
                    
                    self._process_thought(new_thought)
                    thought_count += 1
                
                # Wait before next thought
                time.sleep(self.config.get('dream_interval', 5))
                
            except Exception as e:
                logging.error(f"Error in dream loop: {e}")
                time.sleep(1)
    
    def _process_thought(self, thought: Thought, parent_thought: Optional[Thought] = None):
        """Process a single thought - analyze with all features, store, and display"""
        # Calculate interest score
        thought.interest_score = self.interest_detector.calculate_interest_score(thought.content)

        # NEW FEATURES: Apply all analysis layers
        # 1. Emotional Resonance Detection
        self.emotion_detector.analyze_emotion(thought)

        # 2. Curiosity Ladder Tracking
        topics = self.curiosity_ladder.extract_topics(thought.content)
        for topic in topics:
            depth = self.curiosity_ladder.track_investigation(thought, topic)

        # 3. Concept Graph Building
        self.concept_graph.add_thought_to_graph(thought)

        # 4. Archetype Classification
        self.archetype_system.classify_thought(thought)

        # 5. Insight Maturation Tracking
        self.maturation_tracker.track_insight_evolution(thought, parent_thought)

        # 6. Breakthrough Prediction
        breakthrough_prob = self.breakthrough_predictor.predict_breakthrough_probability(thought)
        if breakthrough_prob > 0.7:
            logging.info(f"High breakthrough probability detected: {breakthrough_prob:.2f}")

        # 7. Dream World Context
        thought.dream_world = self.dream_worlds.current_world

        # Check if it's a gold strike
        if self.interest_detector.is_gold_strike(thought.content, thought.interest_score):
            thought.thought_type = 'gold_strike'
            self.memory.add_golden_thought(thought, "Autonomous discovery during dreaming")
            self.output_manager.save_golden_thought(thought)

            # Share golden thought with community
            self.community_hub.share_discovery(thought, anonymous=True)

            # Train breakthrough predictor
            self.breakthrough_predictor.add_training_example(thought, became_golden=True)
        else:
            # Train with negative example
            self.breakthrough_predictor.add_training_example(thought, became_golden=False)

        # Record challenge insights
        self.challenge_system.record_challenge_insight(thought)

        # Store in memory
        self.memory.add_thought(thought)
        self.thoughts_generated.append(thought)

        # Display thought
        self.output_manager.display_thought(thought)

        # Broadcast to web dashboard and API
        self.dashboard.broadcast_thought(thought)
        self.collab_api.broadcast_to_subscribers(thought)
    
    def stop_dreaming(self):
        """Stop the dreaming process and generate summary with all new metrics"""
        if not self.is_dreaming:
            return

        self.is_dreaming = False

        if self.thoughts_generated:
            print(f"\n🌅 Dreaming session completed. Generated {len(self.thoughts_generated)} thoughts.")

            # Generate and save session summary
            summary = self.output_manager.generate_session_summary(self.thoughts_generated)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            summary_path = self.output_manager.output_dir / f"session_summary_{timestamp}.md"

            with open(summary_path, 'w') as f:
                f.write(summary)

            print(f"Session summary saved to: {summary_path}")

            # NEW: Show comprehensive quality metrics
            metrics = self.quality_metrics.calculate_session_metrics(self.thoughts_generated)
            self.quality_metrics.print_metrics_dashboard(metrics)

            # NEW: Show archetype analysis
            print(self.archetype_system.generate_archetype_report())

            # NEW: Show deepest curiosity investigations
            print("\n🔍 Deepest Investigations:")
            for topic, depth in self.curiosity_ladder.get_deepest_investigations(3):
                print(f"   • {topic}: {depth} thoughts deep")

            # NEW: Show cross-session connections if found
            connections = self.cross_pollinator.find_cross_session_connections(
                self.thoughts_generated[:20], past_sessions_limit=3
            )
            if connections:
                print(f"\n🔗 Found {len(connections)} connections to past sessions")

            # Show golden thoughts if any
            golden_thoughts = [t for t in self.thoughts_generated if t.thought_type == 'gold_strike']
            if golden_thoughts:
                print(f"\n✨ {len(golden_thoughts)} golden discoveries made!")
                for thought in golden_thoughts:
                    print(f"   • {thought.content[:100]}...")
    
    def show_golden_thoughts(self):
        """Display all golden thoughts from memory"""
        golden_thoughts = self.memory.get_golden_thoughts()
        
        if not golden_thoughts:
            print("No golden thoughts discovered yet. Keep dreaming!")
            return
        
        print(f"\n✨ {len(golden_thoughts)} Golden Thoughts Discovered:\n")
        
        for i, thought in enumerate(golden_thoughts, 1):
            print(f"{i}. **Score: {thought['interest_score']:.2f}** - {thought['timestamp']}")
            print(f"   {thought['content']}")
            print(f"   Context: {thought['discovery_context']}")
            print("-" * 60)


def main():
    """Main entry point for the DreamingAI application"""
    print("🧠 DreamingAI - Enhanced Autonomous Reasoning System")
    print("=" * 70)
    print("✨ Now with 20 powerful new features! ✨")
    print("=" * 70)

    # Initialize the dreaming AI
    ai = DreamingAI()

    while True:
        print("\n" + "=" * 70)
        print("MAIN MENU")
        print("=" * 70)
        print("\n🌙 DREAMING:")
        print("  1. start        - Begin standard dreaming session")
        print("  2. collab       - Collaborative multi-model dreaming")
        print("  3. parallel     - Run parallel dream streams")
        print("  4. challenge    - Start dream challenge mode")

        print("\n🌍 DREAM WORLDS:")
        print("  5. worlds       - List and switch dream worlds")

        print("\n📊 ANALYSIS & METRICS:")
        print("  6. golden       - Show golden thoughts")
        print("  7. metrics      - View quality metrics")
        print("  8. archetypes   - Show thinking archetypes")
        print("  9. lineages     - View mature insight lineages")
        print(" 10. meta         - Meta-cognitive analysis")

        print("\n🎬 PLAYBACK & REVIEW:")
        print(" 11. playback     - Replay past sessions")
        print(" 12. community    - Browse community discoveries")

        print("\n📤 EXPORT:")
        print(" 13. synthesize   - Generate essay from thoughts")
        print(" 14. podcast      - Export as podcast script")
        print(" 15. visualize    - Create ASCII art visualization")
        print(" 16. timeline     - Export interactive timeline")

        print("\n🌐 ADVANCED:")
        print(" 17. dashboard    - Launch web dashboard (port 5000)")
        print(" 18. graph        - View concept graph stats")
        print(" 19. steering     - Add gentle dream nudge")

        print("\n❌ OTHER:")
        print(" 20. quit         - Exit application")

        choice = input("\nEnter command: ").strip().lower()

        try:
            # Core dreaming commands
            if choice in ['1', 'start']:
                ai.start_dreaming()

            elif choice in ['2', 'collab', 'collaborative']:
                print("\n🤝 Collaborative Dreaming Mode")
                models = input("Enter models (comma-separated, e.g., gemma2:2b,qwen2.5:0.5b): ").split(',')
                if models:
                    for model in models:
                        ai.collab_engine.add_model(model.strip(), 'balanced')
                    seed = input("Enter discussion seed: ")
                    thoughts = ai.collab_engine.collaborative_think(seed, rounds=3)
                    print(f"\n✨ Generated {len(thoughts)} collaborative thoughts!")
                    for t in thoughts:
                        print(f"\n{t.content}")

            elif choice in ['3', 'parallel']:
                print("\n⚡ Parallel Dream Streams")
                seeds = []
                for i in range(3):
                    seed = input(f"Enter seed {i+1}: ")
                    if seed:
                        seeds.append(seed)
                if seeds:
                    print("\n🌊 Running parallel streams...")
                    results = ai.parallel_streams.run_parallel_dreams(
                        ai.reasoning_engine, seeds, duration=10
                    )
                    for stream_id, thoughts in results.items():
                        print(f"\n{stream_id}: {len(thoughts)} thoughts")

            elif choice in ['4', 'challenge']:
                print("\n🎯 Dream Challenge Mode")
                mystery = input("Plant a mystery seed: ")
                difficulty = input("Difficulty (easy/medium/hard): ") or "medium"
                challenge_id = ai.challenge_system.plant_challenge(mystery, difficulty)
                print(f"Challenge planted! ID: {challenge_id}")
                print("Start a dream session to explore it!")

            # Dream Worlds
            elif choice in ['5', 'worlds']:
                ai.dream_worlds.list_worlds()
                world = input("\nSwitch to world (or press Enter to skip): ").strip()
                if world:
                    if ai.dream_worlds.switch_world(world):
                        print(f"✅ Switched to {world}")
                    else:
                        print("❌ Unknown world")

            # Analysis commands
            elif choice in ['6', 'golden']:
                ai.show_golden_thoughts()

            elif choice in ['7', 'metrics']:
                if ai.thoughts_generated:
                    metrics = ai.quality_metrics.calculate_session_metrics(ai.thoughts_generated)
                    ai.quality_metrics.print_metrics_dashboard(metrics)
                else:
                    print("No session data yet. Start dreaming first!")

            elif choice in ['8', 'archetypes']:
                print(ai.archetype_system.generate_archetype_report())

            elif choice in ['9', 'lineages']:
                lineages = ai.maturation_tracker.get_mature_insights()
                print(f"\n🌱 Found {len(lineages)} mature insight lineages")
                for i, lineage in enumerate(lineages[:5]):
                    print(f"\nLineage {i+1}: {len(lineage)} thoughts")
                    for thought in lineage:
                        print(f"  {thought.maturity_stage}: {thought.content[:80]}...")

            elif choice in ['10', 'meta']:
                if ai.thoughts_generated:
                    print("\n🧠 Performing meta-cognitive analysis...")
                    reflection = ai.meta_analyzer.analyze_thinking_patterns(ai.thoughts_generated)
                    print(f"\n{reflection}")
                else:
                    print("No thoughts to analyze yet!")

            # Playback commands
            elif choice in ['11', 'playback']:
                date = input("Enter date (YYYY-MM-DD): ")
                speed = float(input("Playback speed (0.5-5.0): ") or "1.0")
                ai.playback_theater.replay_session(date, speed=speed)

            elif choice in ['12', 'community']:
                discoveries = ai.community_hub.browse_discoveries(limit=10, min_interest=0.5)
                print(f"\n🌟 Top Community Discoveries:\n")
                for i, disc in enumerate(discoveries, 1):
                    print(f"{i}. [{disc['interest_score']:.2f}] {disc['content'][:100]}...")
                    print(f"   👍 {disc['likes']} likes | {len(disc['comments'])} comments\n")

            # Export commands
            elif choice in ['13', 'synthesize']:
                if ai.thoughts_generated:
                    theme = input("Theme (or press Enter for general): ").strip() or None
                    print("\n📝 Synthesizing essay...")
                    essay = ai.synthesis_engine.synthesize_essay(ai.thoughts_generated, theme)
                    print(f"\n{essay}")
                else:
                    print("No thoughts to synthesize yet!")

            elif choice in ['14', 'podcast']:
                if ai.thoughts_generated:
                    path = ai.multi_exporter.export_to_podcast_script(ai.thoughts_generated)
                    print(f"🎙️ Podcast script exported to: {path}")
                else:
                    print("No thoughts to export yet!")

            elif choice in ['15', 'visualize']:
                if ai.thoughts_generated:
                    path = ai.multi_exporter.export_to_ascii_art_visualization(ai.thoughts_generated)
                    print(f"🎨 Visualization exported to: {path}")
                else:
                    print("No thoughts to visualize yet!")

            elif choice in ['16', 'timeline']:
                if ai.thoughts_generated:
                    path = ai.multi_exporter.export_to_json_timeline(ai.thoughts_generated)
                    print(f"📅 Timeline exported to: {path}")
                else:
                    print("No thoughts to export yet!")

            # Advanced commands
            elif choice in ['17', 'dashboard']:
                if ai.dashboard.enabled:
                    print("\n🌐 Starting web dashboard on http://localhost:5000")
                    print("Press Ctrl+C to stop the server")
                    threading.Thread(target=ai.dashboard.run, daemon=True).start()
                    print("Dashboard running in background. Continue using the menu.")
                else:
                    print("❌ Flask not available. Install flask, flask-socketio, flask-cors")

            elif choice in ['18', 'graph']:
                central = ai.concept_graph.get_central_concepts(10)
                print("\n🕸️ Most Connected Concepts:")
                for concept, count in central:
                    print(f"  • {concept}: {count} connections")

            elif choice in ['19', 'steering']:
                direction = input("What direction to gently nudge? ")
                strength = float(input("Strength (0.1-0.5): ") or "0.3")
                ai.dream_steering.add_gentle_nudge(direction, strength)
                print(f"✅ Gentle nudge added: {direction}")

            elif choice in ['20', 'quit', 'exit', 'q']:
                print("\n👋 Goodbye! Sweet dreams...")
                break

            else:
                print("❌ Invalid command. Please try again.")

        except Exception as e:
            print(f"\n❌ Error: {e}")
            logging.error(f"Command error: {e}", exc_info=True)


if __name__ == "__main__":
    main()

