import { useParams } from 'react-router'

import { ChatWorkspace } from '../components/chat/ChatWorkspace'

/** The chats of one vacancy (spec 045 §10); the general chats are `ChatsPage` (spec 051). */
export function ChatPage() {
  const { id, chatId } = useParams()
  return <ChatWorkspace mode="vacancy" vacancyId={Number(id)} chatId={chatId} />
}
