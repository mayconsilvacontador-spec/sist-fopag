import { redirect } from "next/navigation";

/** O processo de folha agora é um tipo de processo do Protocolo; abas antigas caem na tela certa. */
export default function Page() {
  redirect("/protocolo");
}
