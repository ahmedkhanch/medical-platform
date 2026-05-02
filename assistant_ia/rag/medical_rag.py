"""
assistant_ia/rag/medical_rag.py
Retrieval-Augmented Generation pour documents médicaux.
"""

import os
import logging
from typing import List, Dict, Optional

from langchain_community.document_loaders        import PyPDFLoader, TextLoader
from langchain_text_splitters                    import RecursiveCharacterTextSplitter
from langchain_chroma                            import Chroma
from langchain_ollama                            import OllamaLLM, OllamaEmbeddings
from langchain_core.prompts                      import PromptTemplate
from langchain_core.output_parsers               import StrOutputParser
from langchain_core.runnables                    import RunnablePassthrough
from langchain_core.documents                    import Document

logger = logging.getLogger(__name__)


class MedicalRAG:
    def __init__(self,
                 persist_directory: str = "./data/models/chroma_db",
                 embedding_model:   str = "nomic-embed-text",
                 collection_name:   str = "documents"):

        self.persist_directory = persist_directory
        self.collection_name   = collection_name
        self.vectorstore       = None
        self.retriever         = None
        self.chain             = None

        os.makedirs(persist_directory, exist_ok=True)

        self.embeddings = OllamaEmbeddings(model=embedding_model)

        logger.info(f"✅ RAG médical initialisé (embedding: {embedding_model}, collection: {collection_name})")

    # ══════════════════════════════════════════════════════
    # CHARGEMENT DES DOCUMENTS
    # ══════════════════════════════════════════════════════

    def load_documents(self, documents_dir: str) -> List[Document]:
        if not os.path.exists(documents_dir):
            logger.warning(f"⚠️ Dossier introuvable : {documents_dir}")
            return []

        documents = []
        for filename in os.listdir(documents_dir):
            filepath = os.path.join(documents_dir, filename)
            try:
                if filename.endswith('.pdf'):
                    docs = PyPDFLoader(filepath).load()
                    for doc in docs:
                        doc.metadata['source'] = filename
                    documents.extend(docs)
                    logger.info(f"📄 PDF chargé : {filename} ({len(docs)} pages)")

                elif filename.endswith(('.txt', '.md')):
                    docs = TextLoader(filepath, encoding='utf-8').load()
                    for doc in docs:
                        doc.metadata['source'] = filename
                    documents.extend(docs)
                    logger.info(f"📄 Texte chargé : {filename}")

            except Exception as e:
                logger.error(f"❌ Erreur chargement {filename} : {e}")

        logger.info(f"📚 Total documents chargés : {len(documents)}")
        return documents

    # ══════════════════════════════════════════════════════
    # VECTORSTORE
    # ══════════════════════════════════════════════════════

    def create_vectorstore(self, documents_dir: str,
                            chunk_size: int = 500,
                            chunk_overlap: int = 50) -> bool:
        documents = self.load_documents(documents_dir)
        if not documents:
            logger.warning("⚠️ Aucun document trouvé")
            return False

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", ".", "!", "?", "،", "؛", " "],
        )
        chunks = splitter.split_documents(documents)
        logger.info(f"🔪 {len(chunks)} chunks créés")

        self.vectorstore = Chroma.from_documents(
            documents=chunks,
            embedding=self.embeddings,
            persist_directory=self.persist_directory,
            collection_name=self.collection_name,
        )
        logger.info(f"💾 Base vectorielle sauvegardée dans {self.persist_directory}")
        return True

    def load_vectorstore(self) -> bool:
        if os.path.exists(self.persist_directory) and os.listdir(self.persist_directory):
            try:
                self.vectorstore = Chroma(
                    collection_name=self.collection_name,
                    persist_directory=self.persist_directory,
                    embedding_function=self.embeddings,
                )
                count = self.vectorstore._collection.count()
                logger.info(f"📂 Base vectorielle chargée ({count} documents)")
                return True
            except Exception as e:
                logger.error(f"❌ Erreur chargement base : {e}")
        return False

    def add_document(self, content: str, metadata: Dict) -> bool:
        if not self.vectorstore:
            logger.error("❌ Base non initialisée")
            return False
        self.vectorstore.add_documents([Document(page_content=content, metadata=metadata)])
        logger.info("✅ Document ajouté à la base")
        return True

    # ══════════════════════════════════════════════════════
    # CHAÎNE QA
    # ══════════════════════════════════════════════════════

    def setup_qa_chain(self,
                        llm_model:   str   = None,
                        temperature: float = 0.1) -> bool:
        if not self.vectorstore:
            logger.error("❌ Base vectorielle non initialisée")
            return False

        ollama_url = os.getenv("OLLAMA_URL",  "http://localhost:11434")
        model      = llm_model or os.getenv("OLLAMA_MODEL", "llama3")

        self.llm = OllamaLLM(  # ✅ Store as self.llm (was just local variable)
            model=model,
            base_url=ollama_url,
            temperature=temperature,
            num_predict=512,  # ⚡ Reduced from 1024 (Phase 1 optimization)
        )

        self.retriever = self.vectorstore.as_retriever(
            search_type="similarity",
            search_kwargs={"k": 3},  # ⚡ Reduced from 5 (Phase 1 optimization)
        )

        prompt = PromptTemplate.from_template("""
Tu es un assistant médical qui répond UNIQUEMENT à partir du contexte fourni.
Si la réponse n'est pas dans le contexte, dis "Je ne trouve pas cette information dans mes sources médicales."

Contexte médical :
{context}

Question : {input}

Réponse (avec références aux sources si disponibles) :
""")

        def format_docs(docs: List[Document]) -> str:
            return "\n\n".join(doc.page_content for doc in docs)

        self.chain = (
            {"context": self.retriever | format_docs, "input": RunnablePassthrough()}
            | prompt
            | self.llm  # ✅ Use self.llm instead of local llm
            | StrOutputParser()
        )

        logger.info("✅ Chaîne QA configurée (LCEL)")
        return True

    # ══════════════════════════════════════════════════════
    # REQUÊTE
    # ══════════════════════════════════════════════════════

    def query(self, question: str, language: str = "fr") -> Dict:
        if not self.chain:
            return {'success': False, 'error': 'Chaîne QA non configurée. Appelez setup_qa_chain().'}

        try:
            answer = self.chain.invoke(question)
            docs   = self.retriever.invoke(question) if self.retriever else []

            sources = [
                {
                    'content': doc.page_content[:200] + ("..." if len(doc.page_content) > 200 else ""),
                    'source':  doc.metadata.get('source', 'inconnue'),
                    'page':    doc.metadata.get('page', '?'),
                }
                for doc in docs[:3]
            ]

            return {'success': True, 'answer': answer, 'sources': sources}

        except Exception as e:
            logger.error(f"❌ Erreur RAG query : {e}")
            return {'success': False, 'error': str(e)}


# ══════════════════════════════════════════════════════════════
# DOCUMENTS MÉDICAUX TUNISIENS DE BASE
# ══════════════════════════════════════════════════════════════

TUNISIAN_MEDICAL_DOCS = """
### Protocole de prise en charge de la fièvre chez l'adulte
1. Température < 38.5°C sans signes de gravité : traitement symptomatique à domicile
2. Température ≥ 38.5°C avec signes associés : consultation médicale recommandée
3. Signes d'alerte : raideur de nuque, troubles de conscience, purpura

### Calendrier vaccinal Tunisie 2026
- Naissance : BCG, Hépatite B
- 2 mois : Pentavalent, Rotavirus
- 3 mois : Pentavalent
- 4 mois : Pentavalent, Rotavirus
- 9 mois : Rougeole
- 12 mois : ROR
- 18 mois : Pentavalent

### Numéros d'urgence Tunisie
- SAMU     : 190
- Pompiers : 198
- Police   : 197
- Garde nationale : 193
"""