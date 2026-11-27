import { useParams } from 'react-router'

import { ChatWorkspace } from '../components/chat/ChatWorkspace'

/** The general chats, those without a vacancy (spec 051 §3.1). */
export function ChatsPage() {
  const { chatId } = useParams()
  return <ChatWorkspace mode="general" vacancyId={null} chatId={chatId} />
}
