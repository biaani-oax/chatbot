
-- Usuarios de WhatsApp y Telegram
CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    platform VARCHAR(20) NOT NULL,
    platform_user_id VARCHAR(150) NOT NULL,
    display_name VARCHAR(200),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (platform, platform_user_id)
);

-- Una conversación por usuario y plataforma
CREATE TABLE IF NOT EXISTS conversations (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL UNIQUE
        REFERENCES users(id) ON DELETE CASCADE,
    summary TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Historial de mensajes
CREATE TABLE IF NOT EXISTS messages (
    id BIGSERIAL PRIMARY KEY,
    conversation_id BIGINT NOT NULL
        REFERENCES conversations(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL
        CHECK (role IN ('user', 'assistant', 'tool')),
    content TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation_date
ON messages (conversation_id, created_at DESC);

-- (company_knowledge ya no se usa: el conocimiento vive en conocimiento/*.md.
--  Si existe en tu base no estorba; bórrala con: DROP TABLE company_knowledge;)

-- Identificador del mensaje original de WhatsApp o Telegram
ALTER TABLE messages
ADD COLUMN IF NOT EXISTS platform_message_id VARCHAR(200);

-- Evita guardar dos veces el mismo mensaje de una plataforma
CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_platform_message_id
ON messages (platform_message_id)
WHERE platform_message_id IS NOT NULL;

-- Ajustes del bot que se cambian en vivo (app/settings.py).
-- Cada guardado es una versión nueva; el bot usa siempre la más reciente.
-- La escriben la página (pestaña "Chatbot") y la API /admin del bot.
-- La plataforma web solo puede leer e INSERTAR aquí (nunca cambiar ni borrar versiones).
CREATE TABLE IF NOT EXISTS bot_ajustes (
    id BIGSERIAL PRIMARY KEY,
    datos JSONB NOT NULL,
    autor TEXT NOT NULL,
    creado TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Resultado de cada autoprueba del modelo (al arrancar y al cambiar de modelo/máquina)
CREATE TABLE IF NOT EXISTS bot_autopruebas (
    id BIGSERIAL PRIMARY KEY,
    modelo TEXT NOT NULL,
    ok BOOLEAN NOT NULL,
    motivo TEXT,
    detalle JSONB NOT NULL DEFAULT '{}',
    creado TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Memoria larga (app/memoria.py): hasta qué mensaje (messages.id) llega el
-- resumen guardado en conversations.summary. 0 = todavía no hay resumen.
ALTER TABLE conversations
ADD COLUMN IF NOT EXISTS resumen_hasta BIGINT NOT NULL DEFAULT 0;
