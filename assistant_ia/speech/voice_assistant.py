"""
assistant_ia/speech/voice_assistant.py
Reconnaissance vocale et synthèse vocale
Supporte l'arabe et le français
"""

import os
import tempfile
import base64
from typing import Optional, Dict
import logging

# Pour la reconnaissance vocale
import speech_recognition as sr

# Pour la synthèse vocale
import pyttsx3
# Ou utiliser Google TTS / AWS Polly

logger = logging.getLogger(__name__)


class VoiceAssistant:
    """
    Assistant vocal avec support arabe/français
    """
    
    def __init__(self):
        # Initialiser la reconnaissance
        self.recognizer = sr.Recognizer()
        
        # Initialiser la synthèse vocale
        self.tts_engine = pyttsx3.init()
        
        # Configurer les voix
        self._setup_voices()
        
        logger.info("✅ Assistant vocal initialisé")
    
    def _setup_voices(self):
        """Configure les voix disponibles"""
        voices = self.tts_engine.getProperty('voices')
        
        self.voice_map = {
            'french': None,
            'arabic': None,
            'tunisian': None  # Pas de voix tunisienne native
        }
        
        for voice in voices:
            if 'french' in voice.name.lower() or 'français' in voice.name.lower():
                self.voice_map['french'] = voice.id
            if 'arabic' in voice.name.lower():
                self.voice_map['arabic'] = voice.id
    
    def recognize_from_file(self, audio_path: str, language: str = "fr-FR") -> Optional[str]:
        """
        Reconnaît la parole depuis un fichier audio
        
        Args:
            audio_path: chemin du fichier audio
            language: langue (fr-FR, ar-TN, etc.)
            
        Returns:
            texte reconnu ou None
        """
        try:
            with sr.AudioFile(audio_path) as source:
                audio = self.recognizer.record(source)
                
                if language == "ar-TN" or language == "ar-SA":
                    # Pour l'arabe, utiliser Google (supporte l'arabe)
                    text = self.recognizer.recognize_google(audio, language="ar-SA")
                else:
                    text = self.recognizer.recognize_google(audio, language=language)
                
                return text
                
        except sr.UnknownValueError:
            logger.error("Reconnaissance impossible")
            return None
        except sr.RequestError as e:
            logger.error(f"Erreur service reconnaissance: {e}")
            return None
    
    def recognize_from_microphone(self, language: str = "fr-FR", timeout: int = 5) -> Optional[str]:
        """
        Reconnaît la parole depuis le microphone
        
        Args:
            language: langue
            timeout: temps d'écoute max
            
        Returns:
            texte reconnu
        """
        try:
            with sr.Microphone() as source:
                logger.info("🎤 Adaptation au bruit ambiant...")
                self.recognizer.adjust_for_ambient_noise(source, duration=1)
                
                logger.info("🎤 Parlez maintenant...")
                audio = self.recognizer.listen(source, timeout=timeout)
                
                if language in ["ar-TN", "ar-SA", "ar"]:
                    text = self.recognizer.recognize_google(audio, language="ar-SA")
                else:
                    text = self.recognizer.recognize_google(audio, language=language)
                
                return text
                
        except sr.WaitTimeoutError:
            logger.error("⏰ Temps d'écoute dépassé")
            return None
        except Exception as e:
            logger.error(f"❌ Erreur microphone: {e}")
            return None
    
    def recognize_from_base64(self, audio_base64: str, language: str = "fr-FR") -> Optional[str]:
        """
        Reconnaît la parole depuis une chaîne base64 (pour l'API)
        
        Args:
            audio_base64: audio encodé en base64
            language: langue
        """
        try:
            # Décoder le base64
            audio_bytes = base64.b64decode(audio_base64)
            
            # Sauvegarder temporairement
            with tempfile.NamedTemporaryFile(delete=False, suffix='.wav') as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name
            
            # Reconnaître
            text = self.recognize_from_file(tmp_path, language)
            
            # Nettoyer
            os.unlink(tmp_path)
            
            return text
            
        except Exception as e:
            logger.error(f"Erreur traitement audio: {e}")
            return None
    
    def synthesize_speech(self, text: str, language: str = "french", output_path: Optional[str] = None) -> Optional[str]:
        """
        Synthétise la parole à partir d'un texte
        
        Args:
            text: texte à synthétiser
            language: langue de synthèse
            output_path: chemin de sortie (optionnel)
            
        Returns:
            chemin du fichier audio ou None
        """
        try:
            # Sélectionner la voix appropriée
            if language in self.voice_map and self.voice_map[language]:
                self.tts_engine.setProperty('voice', self.voice_map[language])
            
            # Régler la vitesse
            self.tts_engine.setProperty('rate', 150)
            
            if output_path:
                # Sauvegarder dans un fichier
                self.tts_engine.save_to_file(text, output_path)
                self.tts_engine.runAndWait()
                return output_path
            else:
                # Jouer directement
                self.tts_engine.say(text)
                self.tts_engine.runAndWait()
                return None
                
        except Exception as e:
            logger.error(f"Erreur synthèse vocale: {e}")
            return None
    
    def synthesize_to_base64(self, text: str, language: str = "french") -> Optional[str]:
        """
        Synthétise et retourne en base64 pour l'API
        
        Args:
            text: texte
            language: langue
            
        Returns:
            audio en base64
        """
        with tempfile.NamedTemporaryFile(delete=False, suffix='.wav') as tmp:
            output_path = tmp.name
        
        result = self.synthesize_speech(text, language, output_path)
        
        if result:
            with open(output_path, 'rb') as f:
                audio_base64 = base64.b64encode(f.read()).decode()
            
            os.unlink(output_path)
            return audio_base64
        
        return None


class MultilingualVoiceAssistant(VoiceAssistant):
    """
    Version améliorée avec support arabe tunisien
    Utilise des API cloud pour meilleure reconnaissance
    """
    
    def __init__(self, google_api_key: Optional[str] = None):
        super().__init__()
        self.google_api_key = google_api_key
    
    def recognize_tunisian(self, audio_path: str) -> Optional[str]:
        """
        Reconnaissance spéciale pour le dialecte tunisien
        Utilise Google avec paramètre tunisien si dispo
        """
        try:
            with sr.AudioFile(audio_path) as source:
                audio = self.recognizer.record(source)
                
                # Essayer avec le code tunisien
                try:
                    text = self.recognizer.recognize_google(audio, language="ar-TN")
                    return text
                except:
                    # Fallback sur arabe standard
                    text = self.recognizer.recognize_google(audio, language="ar-SA")
                    
                    # Post-traitement pour approximation tunisienne
                    text = self._approximate_tunisian(text)
                    return text
                    
        except Exception as e:
            logger.error(f"Erreur reconnaissance tunisien: {e}")
            return None
    
    def _approximate_tunisian(self, standard_arabic: str) -> str:
        """
        Approxime l'arabe standard vers le tunisien
        Règles simples de transformation
        """
        tunisian = standard_arabic
        
        # Règles de transformation
        transformations = [
            (r'هذا', 'ها'),
            (r'هذه', 'ها'),
            (r'أنا', 'آنا'),
            (r'أنت', 'إنت'),
            (r'ماذا', 'شنو'),
            (r'لماذا', 'علاش'),
            (r'عندي', 'عندي'),
            (r'أين', 'فين'),
        ]
        
        for pattern, replacement in transformations:
            tunisian = re.sub(pattern, replacement, tunisian)
        
        return tunisian
