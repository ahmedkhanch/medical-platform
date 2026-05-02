"""
rag_engine.py - Moteur RAG médical
Compatible LangChain >=0.3.0
"""

import os
import json
import logging
from typing import List, Dict, Any
from pathlib import Path

# Core LangChain
from langchain_core.documents import Document
from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough

# Loaders
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter

# Embeddings
from langchain_community.embeddings import HuggingFaceEmbeddings

# Vectorstore
from langchain_chroma import Chroma

# LLM
from langchain_ollama import OllamaLLM

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class MedicalRAGEngine:
    """
    Moteur RAG pour documents médicaux - Compatible LangChain >=0.3.0
    Supporte PDF, TXT, MD, JSON
    """

    def __init__(self,
                 persist_directory: str = "chroma_db",
                 embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
                 llm_model: str = "mistral:7b-instruct "):

        self.persist_directory = persist_directory
        self.embedding_model = embedding_model
        self.llm_model = llm_model
        self.vectorstore = None
        self.retriever = None
        self.chain = None

        os.makedirs(persist_directory, exist_ok=True)

        self.embeddings = HuggingFaceEmbeddings(
            model_name=embedding_model,
            model_kwargs={'device': 'cpu'},
            encode_kwargs={'normalize_embeddings': True}
        )

        logger.info(f"✅ Moteur RAG initialisé (embedding: {embedding_model})")

    # =========================================================
    # CHARGEMENT DES DOCUMENTS
    # =========================================================

    def load_pdf(self, pdf_path: str) -> List[Document]:
        """Charge un fichier PDF unique"""
        if not os.path.exists(pdf_path):
            raise FileNotFoundError(f"PDF non trouvé: {pdf_path}")

        loader = PyPDFLoader(pdf_path)
        docs = loader.load()

        for doc in docs:
            doc.metadata['source'] = Path(pdf_path).name

        logger.info(f"📄 PDF chargé: {Path(pdf_path).name} ({len(docs)} pages)")
        return docs

    def load_documents(self, documents_dir: str) -> List[Document]:
        """Charge tous les documents d'un dossier (PDF, TXT, MD, JSON)"""
        documents = []

        if not os.path.exists(documents_dir):
            logger.warning(f"⚠️ Dossier {documents_dir} introuvable")
            return documents

        for filename in os.listdir(documents_dir):
            filepath = os.path.join(documents_dir, filename)

            try:
                if filename.endswith('.pdf'):
                    docs = self.load_pdf(filepath)
                    documents.extend(docs)

                elif filename.endswith(('.txt', '.md')):
                    loader = TextLoader(filepath, encoding='utf-8')
                    docs = loader.load()
                    for doc in docs:
                        doc.metadata['source'] = filename
                    documents.extend(docs)
                    logger.info(f"📄 Texte chargé: {filename}")

                elif filename.endswith('.json'):
                    with open(filepath, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    items = data.items() if isinstance(data, dict) else enumerate(data)
                    for key, value in items:
                        documents.append(Document(
                            page_content=value if isinstance(value, str) else str(value),
                            metadata={'source': filename, 'key': str(key)}
                        ))
                    logger.info(f"📄 JSON chargé: {filename}")

            except Exception as e:
                logger.error(f"❌ Erreur chargement {filename}: {e}")

        logger.info(f"📚 Total documents chargés: {len(documents)}")
        return documents

    # =========================================================
    # VECTORSTORE
    # =========================================================

    def _split_documents(self, documents: List[Document],
                         chunk_size: int = 1000,
                         chunk_overlap: int = 200) -> List[Document]:
        """Découpe les documents en chunks"""
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", ".", "!", "?", "،", "؛", " "],
            length_function=len,
        )
        chunks = text_splitter.split_documents(documents)
        logger.info(f"🔪 Documents découpés en {len(chunks)} chunks")
        return chunks

    def create_vectorstore(self, source,
                           chunk_size: int = 1000,
                           chunk_overlap: int = 200) -> bool:
        """
        Crée la base vectorielle.
        source: chemin vers un PDF ou un dossier de documents
        """
        if os.path.isfile(source) and source.endswith('.pdf'):
            documents = self.load_pdf(source)
        else:
            documents = self.load_documents(source)

        if not documents:
            logger.warning("⚠️ Aucun document trouvé")
            return False

        chunks = self._split_documents(documents, chunk_size, chunk_overlap)

        self.vectorstore = Chroma.from_documents(
            documents=chunks,
            embedding=self.embeddings,
            persist_directory=self.persist_directory
        )

        logger.info(f"💾 Base vectorielle créée dans {self.persist_directory} ({len(chunks)} chunks)")
        return True

    def load_vectorstore(self) -> bool:
        """Charge une base vectorielle existante"""
        if os.path.exists(self.persist_directory) and os.listdir(self.persist_directory):
            try:
                self.vectorstore = Chroma(
                    persist_directory=self.persist_directory,
                    embedding_function=self.embeddings
                )
                count = self.vectorstore._collection.count()
                logger.info(f"📂 Base vectorielle chargée ({count} documents)")
                return True
            except Exception as e:
                logger.error(f"❌ Erreur chargement base: {e}")
        return False

    def add_document(self, content: str, metadata: Dict) -> bool:
        """Ajoute un document à la base existante"""
        if not self.vectorstore:
            logger.error("❌ Base non initialisée")
            return False
        self.vectorstore.add_documents([Document(page_content=content, metadata=metadata)])
        logger.info("✅ Document ajouté à la base")
        return True

    # =========================================================
    # CHAÎNE QA
    # =========================================================

    def setup_qa_chain(self, temperature: float = 0.1) -> bool:
        """Configure la chaîne QA avec LangChain Expression Language"""
        if not self.vectorstore:
            logger.error("❌ Base vectorielle non initialisée")
            return False

        self.retriever = self.vectorstore.as_retriever(
            search_type="similarity",
            search_kwargs={"k": 5}
        )

        llm = OllamaLLM(
            model=self.llm_model,
            temperature=temperature,
            num_predict=1024,
            top_k=10,
            top_p=0.95,
        )

        prompt = PromptTemplate.from_template("""
Tu es un assistant médical pour la région de Sfax, Tunisie.
Tu réponds UNIQUEMENT à partir du contexte fourni.
Si la réponse n'est pas dans le contexte, dis "Je ne trouve pas cette information dans mes sources médicales."
Ne cherche pas sur Internet et n'utilise pas tes connaissances générales.

Contexte médical:
{context}

Question: {input}

Réponse (avec références aux sources si disponibles):
""")

        def format_docs(docs):
            return "\n\n".join(doc.page_content for doc in docs)

        self.chain = (
            {"context": self.retriever | format_docs, "input": RunnablePassthrough()}
            | prompt
            | llm
            | StrOutputParser()
        )

        logger.info("✅ Chaîne QA configurée (LangChain Expression Language)")
        return True

    def initialize(self, source: str) -> bool:
        """
        Pipeline complet: charge les docs, crée la base, configure la chaîne.
        Réutilise la base existante si elle est déjà créée.
        source: chemin vers un PDF ou un dossier
        """
        # Charger base existante ou en créer une nouvelle
        if not self.load_vectorstore():
            ok = self.create_vectorstore(source)
            if not ok:
                return False

        self.setup_qa_chain()
        logger.info("🎯 Moteur RAG prêt !")
        return True

    # =========================================================
    # REQUÊTES
    # =========================================================

    def query(self, question: str) -> Dict[str, Any]:
        """Pose une question au RAG et retourne la réponse avec les sources"""
        if not self.chain:
            return {
                'success': False,
                'error': 'Chaîne QA non configurée. Appelez initialize() d\'abord.',
                'answer': 'Le système de recherche n\'est pas disponible.'
            }

        try:
            answer = self.chain.invoke(question)
            docs = self.retriever.invoke(question) if self.retriever else []

            sources = []
            for doc in docs[:3]:
                sources.append({
                    'content': doc.page_content[:200] + ("..." if len(doc.page_content) > 200 else ""),
                    'source': doc.metadata.get('source', 'inconnue'),
                    'page': doc.metadata.get('page', '?')
                })

            logger.info(f"✅ Réponse générée ({len(answer)} caractères)")
            return {'success': True, 'answer': answer, 'sources': sources}

        except Exception as e:
            logger.error(f"❌ Erreur RAG query: {e}")
            return {
                'success': False,
                'error': str(e),
                'answer': 'Désolé, une erreur est survenue lors de la recherche.'
            }

    def search_similar(self, query: str, k: int = 5) -> List[Dict]:
        """Recherche des documents similaires sans génération de réponse"""
        if not self.vectorstore:
            return []
        return [
            {'content': doc.page_content, 'metadata': doc.metadata}
            for doc in self.vectorstore.similarity_search(query, k=k)
        ]

    def get_stats(self) -> Dict:
        """Retourne des statistiques sur la base vectorielle"""
        if not self.vectorstore:
            return {"error": "Base non initialisée"}
        return {
            "documents_count": self.vectorstore._collection.count(),
            "persist_directory": self.persist_directory,
            "embedding_model": self.embedding_model,
            "llm_model": self.llm_model,
        }


# =========================================================
# CLI
# =========================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Moteur RAG médical")
    parser.add_argument("--pdf", help="Chemin vers un PDF ou un dossier de documents")
    parser.add_argument("--ask", help="Question à poser directement")
    parser.add_argument("--init-only", action="store_true", help="Initialiser la base sans poser de question")
    args = parser.parse_args()

    engine = MedicalRAGEngine()

    if args.init_only:
        if not args.pdf:
            print("❌ --pdf requis avec --init-only")
            exit(1)
        engine.create_vectorstore(args.pdf)
        print("✅ Base créée !")
        print(f"📊 Statistiques: {engine.get_stats()}")

    elif args.ask:
        source = args.pdf or "."
        engine.initialize(source)
        print("\n" + "=" * 50)
        print(f"Question: {args.ask}")
        print("=" * 50)
        result = engine.query(args.ask)
        print(f"\nRéponse:\n{result['answer']}")
        if result.get('sources'):
            print("\n📚 Sources utilisées:")
            for src in result['sources']:
                print(f"  - {src['source']} (page {src['page']}): {src['content']}")
    else:
        parser.print_help()