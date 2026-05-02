"""
assistant_ia/training/tunisian_medical_training.py
Fine-tuning de l'assistant sur données tunisiennes
"""

import json
import random
from typing import List, Dict
import logging

logger = logging.getLogger(__name__)


class TunisianMedicalDataset:
    """
    Dataset de conversations médicales tunisiennes
    Pour fine-tuning ou few-shot learning
    """
    
    # Exemples de conversations en dialecte tunisien
    CONVERSATIONS = [
        {
            'context': 'patient inquiet',
            'dialogue': [
                {
                    'speaker': 'patient',
                    'text': 'عندي سخانة ووجع في راسي من البارح'
                },
                {
                    'speaker': 'assistant',
                    'text': 'كم درجة حرارتك؟ وعندك أعراض وخرا كحة أو برد؟',
                    'action': 'ask_temperature'
                },
                {
                    'speaker': 'patient',
                    'text': 'ما عنديش ميزان حرارة، برشا تعبانة'
                },
                {
                    'speaker': 'assistant',
                    'text': 'إذا عندك صعوبة في التنفس أو ألم في الصدر، اتصل بالنجدة 190. إذا كان فقط سخانة وراسك يوجعك، روح للصيدلية باش تشري ميزان حرارة وباراسيتامول. وإذا ما تحسنتش، روح للطبيب.',
                    'action': 'advice'
                }
            ],
            'tags': ['fever', 'headache', 'home_care']
        },
        {
            'context': 'child fever',
            'dialogue': [
                {
                    'speaker': 'patient',
                    'text': 'ولدي عمره 4 سنين، عندو سخانة 39 درجة'
                },
                {
                    'speaker': 'assistant',
                    'text': 'الرجاء التوجه إلى أقرب مستشفى أو الاتصال بالطبيب فوراً. سخانة عالية عند الطفل ممكن تسبب تشنجات. باش نلقاو مستشفى قريب منك، قلي وين مكانك؟',
                    'action': 'emergency_child_fever'
                }
            ],
            'tags': ['pediatric', 'emergency']
        },
        {
            'context': 'pharmacy search',
            'dialogue': [
                {
                    'speaker': 'patient',
                    'text': 'شنو صيدلية مفتوحة توا في صفاقس؟'
                },
                {
                    'speaker': 'assistant',
                    'text': 'نعم، في صيدلية الليل في شارع الحبيب بورقيبة مفتوحة 24/7. تحب نعطيك العنوان؟',
                    'action': 'show_pharmacy'
                }
            ],
            'tags': ['pharmacy', 'night_service']
        }
    ]
    
    # FAQ tunisienne
    FAQ = [
        {
            'question': 'شنو رقم النجدة في تونس؟',
            'answer': 'رقم النجدة (SAMU) هو 190. للحماية المدنية 198، وللشرطة 197.'
        },
        {
            'question': 'فين نلقى صيدلية ليل في صفاقس؟',
            'answer': 'في صيدلية الليل في شارع الحبيب بورقيبة (قرب ساحة الشهداء) مفتوحة 24/7. برشا صيدليات أخر في الليل حسب النوبة. تحب نعاونك تلقى واحدة قريب منك؟'
        },
        {
            'question': 'عندي وجع في البطن، شنو نعمل؟',
            'answer': 'إذا كان الوجع شديد أو معاه سخانة أو تقيأ، روح للمستشفى. إذا كان خفيف، حاول ترتاح وتشرب شاي بالنعناع. إذا ما تحسنتش، استشر طبيب.'
        },
        {
            'question': 'ولدي رضيع يعطس برشا، شنو نعمل؟',
            'answer': 'إذا كان عمره أقل من 3 أشهر، روح للطبيب. إذا كان أكبر، راقبه. إذا كان عنده سخانة أو صعوبة في التنفس، روح للمستشفى. إذا كان فقط يعطس وينظف أنفه، ممكن يكون عندو حساسية أو برد خفيف.'
        }
    ]
    
    @classmethod
    def get_training_examples(cls, n: int = 10) -> List[Dict]:
        """Récupère n exemples d'entraînement"""
        examples = []
        
        # Ajouter des conversations
        for conv in cls.CONVERSATIONS[:n//2]:
            for i, turn in enumerate(conv['dialogue']):
                if turn['speaker'] == 'patient':
                    examples.append({
                        'prompt': turn['text'],
                        'completion': conv['dialogue'][i+1]['text'] if i+1 < len(conv['dialogue']) else '',
                        'context': conv['context'],
                        'tags': conv['tags']
                    })
        
        # Ajouter des FAQ
        for faq in cls.FAQ[:n//2]:
            examples.append({
                'prompt': faq['question'],
                'completion': faq['answer'],
                'tags': ['faq']
            })
        
        return examples
    
    @classmethod
    def get_few_shot_prompt(cls, user_query: str) -> str:
        """
        Génère un prompt few-shot avec exemples similaires
        """
        # Chercher des exemples similaires
        similar_examples = []
        query_words = set(user_query.lower().split())
        
        for ex in cls.get_training_examples(5):
            ex_words = set(ex['prompt'].lower().split())
            similarity = len(query_words & ex_words) / len(query_words | ex_words)
            if similarity > 0.3:
                similar_examples.append(ex)
        
        # Construire le prompt
        prompt = "Voici des exemples de conversations médicales en tunisien:\n\n"
        
        for ex in similar_examples[:3]:
            prompt += f"Patient: {ex['prompt']}\n"
            prompt += f"Assistant: {ex['completion']}\n\n"
        
        prompt += f"Maintenant, réponds à cette question en tunisien:\n"
        prompt += f"Patient: {user_query}\n"
        prompt += f"Assistant: "
        
        return prompt
    
    @classmethod
    def validate_response(cls, response: str, expected_topic: str) -> bool:
        """
        Valide qu'une réponse couvre le sujet attendu
        """
        response_lower = response.lower()
        
        # Mots-clés par sujet
        topics = {
            'emergency': ['190', '198', 'urgent', 'نجدة', 'مستشفى'],
            'fever': ['سخانة', 'fièvre', 'باراسيتامول', 'paracétamol'],
            'pharmacy': ['صيدلية', 'pharmacie', 'ليل', 'nuit'],
            'appointment': ['موعد', 'rendez-vous', 'طبيب', 'médecin']
        }
        
        if expected_topic in topics:
            return any(keyword in response_lower for keyword in topics[expected_topic])
        
        return True


class TunisianMedicalTrainer:
    """
    Entraînement et adaptation de l'assistant
    """
    
    def __init__(self, assistant):
        self.assistant = assistant
        self.dataset = TunisianMedicalDataset()
    
    def few_shot_respond(self, user_id: str, message: str) -> str:
        """
        Répond en utilisant few-shot learning avec exemples tunisiens
        """
        # Détecter le sujet
        intent = self.assistant.detect_intent(message)
        
        # Générer prompt few-shot
        few_shot_prompt = self.dataset.get_few_shot_prompt(message)
        
        # Utiliser le LLM avec ce prompt
        if self.assistant.model_type == "ollama":
            response = self.assistant.llm.invoke(few_shot_prompt)
        else:
            response = "Je n'ai pas compris. Pouvez-vous répéter?"
        
        return response
    
    def augment_training_data(self, conversation: Dict):
        """
        Ajoute une conversation réelle aux données d'entraînement
        """
        # Sauvegarder pour amélioration future
        training_file = "training_data.json"
        
        try:
            with open(training_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except:
            data = []
        
        data.append({
            'timestamp': datetime.datetime.now().isoformat(),
            'conversation': conversation
        })
        
        with open(training_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        
        logger.info(f"💾 Donnée d'entraînement ajoutée")
