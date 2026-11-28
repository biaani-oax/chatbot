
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